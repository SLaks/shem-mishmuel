"""Offline regression tests for the 15-item Chanukah systemic fixes.

Covers:
  1. High-precision shadow 2-word idiom vocalizer (exact consonants, no stopword/proclitic collisions,
     rejecting `הַוּלְךָ`, `וּמָמָה`, `שֶׁשַּׁלְּחוֹ`, `מִיֹּצֵר`, `מִּדֹּת`, `וּמָּסְרוּ`).
  2. Universal Hebrew phonological laws (`vowel_before_shuruk_vav`, `word_initial_non_bgdkft_dagesh`,
     `dagesh_after_initial_shuruk_vav`) + auto-repair & 8 new declarative nikud rules.
  3. `Midrash Lekach Tov` (Tier 4 Rishon) & 19th-c. supercommentaries (Tier 6), explicit `targum`
     citation zone, and `Avot 5:16` canonical Mishnah check.
  4. Multi-token leading bibliographic locator & meta-bridge span trimming (`ריש הלכות חנוכה`,
     `ויקרא פרשה כ"ט`, `ובתרגום דקאי`) while preserving source-aligned heads (`סוף שיון יטול`).
  5. Liturgy & non-quoting sequential `cited_via` suppression (`Al HaNissim` never chains `Deuteronomy 25:1`).
  6. Oral-master -> disciple-witness resolution (`smlib.disciple_witnesses`) + adaptive learning.
  7. Inflection-tolerant morphological `core_stem_entries` quote memory (`והחשיכו עיני ישראל בגזירתם`).
  8. Report auditor classification and process-audit counters (`ingest_user_report`).
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import tempfile
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import source_license_resolver as slr
import citation_zone_matcher as czm
import hebrew_ref_resolver as hrr
import ingest_user_report as iur
import repair_nikud_and_homographs as rnh
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.chronology import (
    TIER_CHAZAL,
    TIER_LATE_ACHARONIM,
    TIER_RISHONIM,
    classify_witness_chronology,
)
from smlib.citation_matcher import close_citation_spans
from smlib.corpus_quote_memory import build_corpus_quote_memory, find_memory_quote_matches
from smlib.disciple_witnesses import (
    find_disciple_witness_matches,
    record_disciple_witness_learning,
)
from smlib.hebrew_norm import is_phonologically_impossible_nikud, strip_spurious_leading_dagesh
from smlib.hebrew_text import strip_diacritics
from smlib.io import bump_sqlite_corpus_epoch, open_sqlite


class TestChanukah15SystemicFixes(unittest.TestCase):
    def test_universal_phonological_laws_and_dagesh_strip(self) -> None:
        self.assertEqual(is_phonologically_impossible_nikud("הַוּלְךָ"), "vowel_before_shuruk_vav")
        self.assertEqual(is_phonologically_impossible_nikud("הַוֹּלֵךְ"), "vowel_before_shuruk_vav")
        self.assertEqual(is_phonologically_impossible_nikud("מִּדֹּת"), "word_initial_non_bgdkft_dagesh")
        self.assertEqual(is_phonologically_impossible_nikud("נֵּרוֹת"), "word_initial_non_bgdkft_dagesh")
        self.assertEqual(is_phonologically_impossible_nikud("וּמָּסְרוּ"), "dagesh_after_initial_shuruk_vav")
        # Valid forms must remain clean
        self.assertIsNone(is_phonologically_impossible_nikud("הוֹלֵךְ"))
        self.assertIsNone(is_phonologically_impossible_nikud("מִדַּת"))
        self.assertIsNone(is_phonologically_impossible_nikud("וּמָסְרוּ"))
        self.assertIsNone(is_phonologically_impossible_nikud("כּוּלָּם"))
        self.assertIsNone(is_phonologically_impossible_nikud("קְדוּשָּׁה"))
        self.assertIsNone(is_phonologically_impossible_nikud("בְּרֵאשִׁית"))
        # Valid double-vav consonantal dagesh forms must NOT be flagged as shuruk-vav
        self.assertIsNone(is_phonologically_impossible_nikud("הִשְׁתַּוּוּת"))
        self.assertIsNone(is_phonologically_impossible_nikud("הִתְהַוּוּת"))
        self.assertIsNone(is_phonologically_impossible_nikud("נִצְטַוּוּ"))
        self.assertIsNone(is_phonologically_impossible_nikud("לְקַוּוֹת"))
        self.assertIsNone(is_phonologically_impossible_nikud("לְצַוּוֹת"))
        self.assertIsNone(is_phonologically_impossible_nikud("זִוּוּג"))
        self.assertEqual(strip_spurious_leading_dagesh("מִּדֹּת"), "מִדֹּת")
        self.assertEqual(strip_spurious_leading_dagesh("וּמָּסְרוּ"), "וּמָסְרוּ")

    def test_shadow_idiom_blocks_corrupt_cross_word_collisions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            with open_sqlite(db_p) as conn:
                conn.execute(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        category TEXT NOT NULL,
                        he_text TEXT NOT NULL,
                        word_count INTEGER NOT NULL DEFAULT 10
                    )
                    """
                )
                conn.execute("CREATE TABLE corpus_meta (key TEXT PRIMARY KEY, value TEXT)")
                conn.execute("INSERT INTO corpus_meta VALUES ('corpus_epoch', '1')")
                conn.executemany(
                    "INSERT INTO segments VALUES (?, ?, ?, 8)",
                    [
                        ("I Chronicles 29:16", "tanach", "הִיא וּלְךָ הַכֹּל"),
                        ("Ezekiel 32:15", "tanach", "שְׁמָמָה נִהְיְתָה"),
                        ("II Samuel 19:32", "tanach", "לְשַׁלְּחוֹ אֶת הַיַּרְדֵּן"),
                        ("Pirkei Avot 4:22", "mishnah_tosefta", "הוּא הַיּוֹצֵר הוּא הַבּוֹרֵא"),
                        ("Psalms 34:15", "tanach", "סוּר מֵרָע וַעֲשֵׂה־טוֹב"),
                        ("Psalms 37:27", "tanach", "סוּר מֵרָע וַעֲשֵׂה־טוֹב"),
                    ],
                )
                bump_sqlite_corpus_epoch(conn)
                conn.commit()

            with open_sqlite(db_p, readonly=True) as conn:
                idioms = rnh.build_shadow_idiom_index(conn.cursor())
                raw = "הוא הולך וממה נהייתה ששלחו את שהוא מיצר סור מרע עשה טוב"
                tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
                choices = [
                    "הוּא",
                    "הוֹלֵךְ",
                    "וּמִמַּה",
                    "נִהְיְיתָה",
                    "שֶׁשָּׁלְחוּ",
                    "אֶת",
                    "שֶׁהוּא",
                    "מֵיצֵר",
                    "סוּר",
                    "מְרַע",
                    "עָשָׂה",
                    "טוֹב",
                ]
                tags = ["dicta_ktm"] * len(choices)
                rnh.overlay_shadow_idioms(tok_spans, idioms, choices, tags)
                # None of the 4 Dicta-correct words may be corrupted
                self.assertEqual(choices[1], "הוֹלֵךְ")
                self.assertEqual(choices[2], "וּמִמַּה")
                self.assertEqual(choices[4], "שֶׁשָּׁלְחוּ")
                self.assertEqual(choices[7], "מֵיצֵר")
                # Genuine 2-word Psalm 34:15 idioms must still be vocalized
                self.assertEqual(choices[9], "מֵרָע")
                self.assertEqual(unicodedata.normalize("NFC", choices[10]), unicodedata.normalize("NFC", "עֲשֵׂה"))

    def test_chanukah_declarative_nikud_rules_and_valency(self) -> None:
        raw_words = [
            "את",
            "מדת",
            "הקשת",
            "ששלחו",
            "את",
            "וממה",
            "נהייתה",
            "עלתה",
            "התעוררת",
            "מתרדמתם",
            "והצרו",
            "להם",
            "מיצר",
            "ודחיק",
            "הוא",
            "הולך",
            "ומסרו",
            "ששה",
            "מדת",
            "הרעות",
            "בהדלקתו",
            "את",
        ]
        choices = [
            "אֶת",
            "מִּדֹּת",
            "הַקֶּשֶׁת",
            "שֶׁשַּׁלְּחוֹ",
            "אֶת",
            "וּמָמָה",
            "נִהְיְיתָה",
            "עָלְתָה",
            "הִתְעוֹרַרְתְּ",
            "מִתַּרְדַּמְתָּם",
            "וְהֻצְּרוּ",
            "לָהֶם",
            "מִיֹּצֵר",
            "וּדְחֵיק",
            "הוּא",
            "הַוּלְךָ",
            "וּמָּסְרוּ",
            "שִׁשָּׁה",
            "מִדֹּת",
            "הָרָעוֹת",
            "בְּהַדְלָקָתוֹ",
            "אֶת",
        ]
        all_opts: list[list[str]] = [[c] for c in choices]
        all_opts[3] = ["שֶׁשַּׁלְּחוֹ", "שֶׁשָּׁלְחוּ"]
        all_opts[15] = ["הַוּלְךָ", "הוֹלֵךְ"]
        tags = ["dicta_ktm"] * len(choices)

        rnh.apply_collocation_guardrails(raw_words, all_opts, choices, tags)

        self.assertEqual(choices[1], "מִדַּת")
        self.assertEqual(choices[3], "שֶׁשָּׁלְחוּ")
        self.assertEqual(choices[5], "וּמִמָּה")
        self.assertEqual(choices[8], "הִתְעוֹרְרֻת")
        self.assertEqual(choices[9], "מִתַּרְדֵּמָתָם")
        self.assertEqual(choices[10], "וְהֵצֵרוּ")
        self.assertEqual(choices[12], "מֵיצֵר")
        self.assertEqual(choices[13], "וְדָחִיק")
        self.assertEqual(choices[15], "הוֹלֵךְ")
        self.assertEqual(choices[16], "וּמָסְרוּ")
        # Plural `ששה מדת הרעות` and verbal noun `בהדלקתו את` must stay untouched
        self.assertEqual(choices[18], "מִדֹּת")
        self.assertEqual(choices[20], "בְּהַדְלָקָתוֹ")
        for rt, ch in zip(raw_words, choices, strict=True):
            self.assertEqual(strip_diacritics(ch), strip_diacritics(rt))

    def test_lekach_tov_chronology_targum_zone_and_avot_canonical(self) -> None:
        lt_tier, lt_yr = classify_witness_chronology("Midrash Lekach Tov, Leviticus 9:1:2", "midrash_aggadah")
        self.assertEqual(lt_tier, TIER_RISHONIM)
        self.assertEqual(lt_yr, 1108)

        br_tier, br_yr = classify_witness_chronology(
            "Beur HaRe'em on Midrash Lekach Tov, Deuteronomy, Vaetchanan 2", "midrash_aggadah"
        )
        self.assertEqual(br_tier, TIER_LATE_ACHARONIM)
        self.assertGreaterEqual(br_yr or 0, 1850)

        nc_tier, _ = classify_witness_chronology(
            "Notes and Corrections on Midrash Lekach Tov, Genesis 46:18", "midrash_aggadah"
        )
        self.assertEqual(nc_tier, TIER_LATE_ACHARONIM)

        tg_tier, _ = classify_witness_chronology("Targum Jonathan on I Samuel 2:4", "rishonim")
        self.assertEqual(tg_tier, TIER_CHAZAL)

        # Explicit targum zone must accept Targum Jonathan and reject Midrash Lekach Tov
        czm.clear_zone_registry_cache()
        zreg = czm.get_zone_registry()
        t_rule = zreg.classify_token("ובתרגום", "ובתרגום")
        self.assertIsNotNone(t_rule)
        assert t_rule is not None
        self.assertEqual(t_rule.zone_id, "targum")
        zone_stub = {"cue_kind": "targum", "locus_text": ""}
        self.assertTrue(zreg.is_compatible(zone_stub, "Targum Jonathan on I Samuel 2:4", overlap=0.7))
        self.assertFalse(zreg.is_compatible(zone_stub, "Midrash Lekach Tov, Deuteronomy 3:23:3", overlap=0.7))

        # Avot 5:16 is canonical Tannaitic Mishnah
        self.assertTrue(hrr.is_canonical_mishnah_tosefta_ref("Avot 5:16"))

    def test_close_citation_spans_trims_leading_locators_and_meta_bridges(self) -> None:
        raw = (
            'וכלשון הרמב"ם ריש הלכות חנוכה בבית שני כשמלכו יון גזרו גזירות על ישראל, '
            'ובמדרש ויקרא פרשה כ"ט שר של בבל עולה ע\' עווקים ושל מדי נ"ב ושל יון ק"פ, '
            "ובתרגום דקאי על מלחמת היוונים וקשת גבורים הם היוונים ונכשלים הם חשמונאי ובניו, "
            'וברש"י סוף שיון יטול המלוכה מיד מלכי פרס.'
        )
        cits = [
            {
                "citation_id": "c-rambam",
                "seg_index": 2,
                "sefaria_ref": "Mishneh Torah, Scroll of Esther and Hanukkah 3:1",
                "display_ref_he": 'רמב"ם, הלכות מגילה וחנוכה ג׳:א׳',
                "canonical_excerpt_he": "בְבַיִת שֵׁנִי כְּשֶׁמַּלְכֵי יָוָן גָּזְרוּ גְּזֵרוֹת עַל יִשְׂרָאֵל",
                "source_anchor": {
                    "char_start": raw.index("ריש הלכות חנוכה"),
                    "char_end": raw.index(", ובמדרש"),
                    "exact_text": raw[raw.index("ריש הלכות חנוכה") : raw.index(", ובמדרש")],
                },
            },
            {
                "citation_id": "c-midrash",
                "seg_index": 2,
                "sefaria_ref": "Vayikra Rabbah 29:2",
                "display_ref_he": "ויקרא רבה כ״ט:ב׳",
                "canonical_excerpt_he": "שָׂרָהּ שֶׁל בָּבֶל עוֹלֶה שִׁבְעִים עֲוָקִים וְשֶׁל מָדַי חֲמִשִּׁים וּשְׁנַיִם וְשֶׁל יָוָן מֵאָה וּשְׁמוֹנִים",
                "source_anchor": {
                    "char_start": raw.index('ויקרא פרשה כ"ט'),
                    "char_end": raw.index(", ובתרגום"),
                    "exact_text": raw[raw.index('ויקרא פרשה כ"ט') : raw.index(", ובתרגום")],
                },
            },
            {
                "citation_id": "c-targum",
                "seg_index": 2,
                "sefaria_ref": "Targum Jonathan on I Samuel 2:4",
                "display_ref_he": "תרגום יונתן על שמואל א ב׳:ד׳",
                "canonical_excerpt_he": "עַל מַלְכוּת מַקְדוֹן אִתְנַבִּיאַת קַשְׁתַּת דְגִבָּרֵי מִקְדוּנָאֵי יִתַּבְּרִין וּדְבֵית חַשְׁמוֹנָאֵי",
                "source_anchor": {
                    "char_start": raw.index("ובתרגום"),
                    "char_end": raw.index(', וברש"י'),
                    "exact_text": raw[raw.index("ובתרגום") : raw.index(', וברש"י')],
                },
            },
            {
                "citation_id": "c-rashi",
                "seg_index": 2,
                "sefaria_ref": "Rashi on Zechariah 9:13:1",
                "display_ref_he": 'רש"י על זכריה ט׳:י״ג:א׳',
                "canonical_excerpt_he": "סוֹף שֶׁאַנְטִיוֹכוּס יִטֹּל הַמְּלוּכָה מִיַּד מַלְכֵי פָרַס",
                "source_anchor": {
                    "char_start": raw.index("סוף שיון"),
                    "char_end": raw.index("."),
                    "exact_text": raw[raw.index("סוף שיון") : raw.index(".")],
                },
            },
        ]
        changed = close_citation_spans(raw, cits, seg_index=2)
        self.assertTrue(changed)
        self.assertTrue(cits[0]["source_anchor"]["exact_text"].startswith("בבית שני"))
        self.assertTrue(cits[1]["source_anchor"]["exact_text"].startswith("שר של בבל"))
        self.assertTrue(cits[2]["source_anchor"]["exact_text"].startswith("על מלחמת היוונים"))
        # Source-aligned `סוף` in Rashi MUST be preserved!
        self.assertTrue(cits[3]["source_anchor"]["exact_text"].startswith("סוף שיון"))

    def test_liturgy_and_non_quoting_parents_do_not_chain_cited_via(self) -> None:
        raw = "וכבר פרשנו הלשון רבת את ריבם, כי ריב הוא עוד טרם ירדו למשפט כמ\"ש כי יהי' ריב בין אנשים ונגשו אל משפט ושפטום"
        doc = {
            "maamar_id": "test-chain-01",
            "segments": [{"seg_index": 3, "source_raw": raw}],
            "citations": [
                {
                    "citation_id": "c-siddur",
                    "seg_index": 3,
                    "category": "rishonim",
                    "sefaria_ref": "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving 7",
                    "display_ref_he": "סידור אשכנז ז׳",
                    "source_text_available": True,
                    "canonical_excerpt_he": "עָמַדְתָּ לָהֶם בְּעֵת צָרָתָם רַבְתָּ אֶת־רִיבָם דַּנְתָּ אֶת־דִּינָם",
                    "source_anchor": {
                        "char_start": raw.index("רבת את ריבם"),
                        "char_end": raw.index("רבת את ריבם") + len("רבת את ריבם"),
                        "exact_text": "רבת את ריבם",
                    },
                },
                {
                    "citation_id": "c-deut",
                    "seg_index": 3,
                    "category": "tanach",
                    "sefaria_ref": "Deuteronomy 25:1",
                    "display_ref_he": "דברים כ״ה:א׳",
                    "source_text_available": True,
                    "canonical_excerpt_he": "כִּי־יִהְיֶה רִיב בֵּין אֲנָשִׁים וְנִגְּשׁוּ אֶל־הַמִּשְׁפָּט וּשְׁפָטוּם",
                    "source_anchor": {
                        "char_start": raw.index("כי יהי' ריב"),
                        "char_end": len(raw),
                        "exact_text": raw[raw.index("כי יהי' ריב") :],
                    },
                    "cited_via": [
                        {
                            "citation_id": "c-siddur",
                            "sefaria_ref": "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving 7",
                            "display_he": "סידור אשכנז ז׳",
                            "source_text_available": True,
                            "source_provider": "sefaria",
                        }
                    ],
                },
            ],
        }
        changed = ccb.link_citation_chains(doc)
        self.assertTrue(changed)
        self.assertNotIn("cited_via", doc["citations"][1])
        self.assertNotIn("chain_children", doc["citations"][0])
        # Verify ingest_user_report classifies & detects false_cited_via_link
        self.assertEqual(
            iur.classify_item_signature({"category": "citation", "context": "Should not be linked to על הניסים"}),
            "false_cited_via_link",
        )
        self.assertEqual(
            iur.classify_item_signature({"category": "citation", "context": "Span too long"}),
            "span_boundary_error",
        )

    def test_disciple_witness_resolver_and_adaptive_learning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            lp = Path(td) / "pipeline_learning.json"
            with open_sqlite(db_p) as conn:
                conn.execute(
                    """
                    CREATE TABLE segments (
                        sefaria_ref TEXT PRIMARY KEY,
                        he_ref TEXT,
                        sefaria_url TEXT,
                        he_text TEXT,
                        he_consonants TEXT
                    )
                    """
                )
                conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(he_consonants)")
                txt = (
                    'והוצאתי אתכם כו\' סבלות מצרים כו\'. שמעתי מאא"ז מו"ר זצלה"ה '
                    'פי\' סבלות שלא יוכלו לסבול עכ"פ טומאת מצרים. ומזה בא הגאולה אח"כ.'
                )
                conn.execute(
                    "INSERT INTO segments VALUES (?,?,?,?,?)",
                    (
                        "Sefat Emet, Exodus, Vaera 1:4",
                        "שפת אמת, שמות, וארא א׳:ד׳",
                        "https://www.sefaria.org/Sefat_Emet,_Exodus,_Vaera_1.4",
                        txt,
                        "והוצאתי אתכם סבלות מצרים שמעתי מאאז מור זצלהה פי סבלות שלא יוכלו לסבול טומאת מצרים",
                    ),
                )
                conn.execute(
                    "INSERT INTO segments_fts(rowid, he_consonants) VALUES (1, ?)",
                    ("והוצאתי אתכם סבלות מצרים שמעתי מאאז מור זצלהה פי סבלות שלא יוכלו לסבול טומאת מצרים",),
                )
                conn.commit()

            store = AdaptiveLearningStore.load(lp)
            clause = 'וכענין שהגיד כ"ק אדמו"ר הרי"ם זצללה"ה מגור בפסוק והוצאתי אתכם מתחת סבלות מצרים, דהיינו שלא יסבלו עוד את טומאת מצרים'
            with open_sqlite(db_p, readonly=True) as conn:
                matches = find_disciple_witness_matches(clause, sqlite_cur=conn.cursor(), store=store)
                self.assertEqual(len(matches), 1)
                self.assertEqual(matches[0].sefaria_ref, "Sefat Emet, Exodus, Vaera 1:4")
                self.assertEqual(matches[0].master_id, "harim_gur")
                self.assertTrue(matches[0].has_attribution_marker)

                # Non-Chassidic homograph ("גור אריה") must NOT trigger harim_gur
                gur_aryeh_clause = 'וכמ"ש בספר גור אריה על פסוק והוצאתי אתכם מתחת סבלות מצרים'
                self.assertEqual(
                    find_disciple_witness_matches(gur_aryeh_clause, sqlite_cur=conn.cursor(), store=store),
                    [],
                )

                # Record 2 distinct sources into AdaptiveLearningStore so natural 2-source promotion activates
                record_disciple_witness_learning(
                    store,
                    master_id="harim_gur",
                    clause_he=clause,
                    sefaria_ref="Sefat Emet, Exodus, Vaera 1:4",
                    he_ref='שפת אמת, שמות, וארא תרל"א',
                    source_id="chanukah-5678-03",
                )
                record_disciple_witness_learning(
                    store,
                    master_id="harim_gur",
                    clause_he=clause,
                    sefaria_ref="Sefat Emet, Exodus, Vaera 1:4",
                    he_ref='שפת אמת, שמות, וארא תרל"א',
                    source_id="chanukah-5680-06",
                )
                sibling = 'כ"ק אדמו"ר הרי"ם מגור בפסוק והוצאתי אתכם מתחת סבלות מצרים שלא יוכלו לסבול טומאת מצרים'
                learned_hits = find_disciple_witness_matches(sibling, sqlite_cur=conn.cursor(), store=store)
                self.assertTrue(learned_hits)
                self.assertEqual(learned_hits[0].sefaria_ref, "Sefat Emet, Exodus, Vaera 1:4")
                self.assertTrue(learned_hits[0].learned)

    def test_corpus_quote_memory_core_stem_recalls_inflected_midrash(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sefaria.sqlite"
            with open_sqlite(db_p) as conn:
                conn.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(he_consonants)")
                conn.execute(
                    "INSERT INTO segments_fts VALUES (?)",
                    ("וחשך זה מלכות יון שהחשיכה עיניהם של ישראל בגזירותיהן",),
                )
                conn.commit()

            shard_docs = {
                "chanukah-5676-05": {
                    "maamar_id": "chanukah-5676-05",
                    "citations": [
                        {
                            "citation_mode": "direct_quote",
                            "sefaria_ref": "Bereishit Rabbah 2:4",
                            "category": "midrash_aggadah",
                            "usage_role": "proof_text",
                            "verification": {
                                "status": "verified_exact",
                                "accuracy_scores": {"triage_tier": "high", "composite_score": 0.92, "action_flags": []},
                            },
                            "source_anchor": {"exact_text": "שהחשיכה עיניהם של ישראל בגזירותיהם"},
                        }
                    ],
                },
                "chanukah-5680-01": {
                    "maamar_id": "chanukah-5680-01",
                    "citations": [
                        {
                            "citation_mode": "direct_quote",
                            "sefaria_ref": "Bereshit Rabbah 2:4",
                            "category": "midrash_aggadah",
                            "usage_role": "proof_text",
                            "verification": {
                                "status": "verified_exact",
                                "accuracy_scores": {"triage_tier": "high", "composite_score": 0.92, "action_flags": []},
                            },
                            "source_anchor": {"exact_text": "שהחשיכו עיניהם של ישראל בגזירתם"},
                        }
                    ],
                },
            }
            with open_sqlite(db_p, readonly=True) as conn:
                mem = build_corpus_quote_memory(
                    sqlite_cur=conn.cursor(),
                    shard_docs=shard_docs,
                    learning_path=Path(td) / "no_learning.json",
                    write=False,
                )
            self.assertGreaterEqual(mem["core_stem_entry_count"], 1)
            raw_inflected = 'רצו ליקח מהם גם את דתם ובית חייהם והחשיכו עיני ישראל בגזירתם וכלשון הרמב"ם'
            hits = find_memory_quote_matches(raw_inflected, mem)
            self.assertTrue(any(ref == "Bereshit Rabbah 2:4" for _, _, ref, _ in hits))

    def test_disciple_witness_preserved_by_honesty_and_stale_url_synced(self) -> None:
        from smlib.disciple_witnesses import is_registered_disciple_witness_for_window

        win = 'שהגיד כ"ק אדמו"ר הרי"ם זצללה"ה מגור בפסוק והוצאתי אתכם מתחת סבלות מצרים'
        self.assertTrue(is_registered_disciple_witness_for_window("Sefat Emet, Exodus, Vaera 1:4", win))
        self.assertFalse(is_registered_disciple_witness_for_window("Rashi on Exodus 6:6", win))

        doc = {
            "maamar_id": "chanukah-5678-03",
            "segments": [{"seg_index": 3, "source_raw": win}],
            "citations": [
                {
                    "citation_id": "cit-dw-chanukah-5678-03-s03-01",
                    "seg_index": 3,
                    "sefaria_ref": "Sefat Emet, Exodus, Vaera 1:4",
                    "display_ref_he": "שפת אמת, שמות, וארא א׳:ד׳",
                    "sefaria_url": "https://www.sefaria.org/Sefat_Emet%2C_Exodus%2C_Vaera_1.4",
                    "source_url": "https://www.sefaria.org/Old_Stale_Ref_1.1",
                    "source_provider": "sefaria",
                    "source_text_available": True,
                    "category": "acharonim_chassidus",
                    "source_anchor": {"char_start": 0, "char_end": len(win), "exact_text": win},
                    "verification": {"status": "verified_exact"},
                }
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sef.sqlite"
            with open_sqlite(db_p) as conn:
                conn.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
                conn.commit()
                ccb.enforce_primary_source_honesty(doc, conn.cursor(), {}, slr.SourceLicenseResolver.empty())
                self.assertEqual(doc["citations"][0]["sefaria_ref"], "Sefat Emet, Exodus, Vaera 1:4")
                self.assertTrue(doc["citations"][0]["source_text_available"])
                changed = ccb.sync_shard_citation_invariants(doc, {})
                self.assertTrue(changed)
                self.assertEqual(
                    doc["citations"][0]["source_url"],
                    "https://www.sefaria.org/Sefat_Emet%2C_Exodus%2C_Vaera_1.4",
                )
                # Quote-worthiness must also retain registered disciple witnesses (not archive as unattributed Tier 6 / era_mismatch)
                from smlib.quote_worthiness import evaluate_citation_worthiness
                from smlib.works_registry import get_works_registry

                lp = Path(td) / "pl.json"
                dec = evaluate_citation_worthiness(
                    doc["citations"][0],
                    win,
                    seg_citations=doc["citations"],
                    sqlite_cur=conn.cursor(),
                    store=AdaptiveLearningStore.load(lp),
                    reg=get_works_registry(),
                )
                self.assertTrue(dec.keep, f"Expected disciple witness kept, got {dec}")


if __name__ == "__main__":
    unittest.main()
