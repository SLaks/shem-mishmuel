"""Cross-language Python <-> TypeScript golden subprocess parity tests (`Node 24` JSON-over-stdio).

Executes real TypeScript modules in a single batched Node subprocess and asserts 1-to-1
agreement with `scripts/smlib/` across Hebrew diacritic/Masoretic separator handling,
`norm_search_text`, `norm_client_query`, `core_hebrew_stem`, `is_valid_proclitic_prefix`,
`int_to_hebrew_gematria` (`1..9999`), `infer_source_provider_from_url` (all 14 providers),
exhaustive `68 x 68` `is_calendar_bridge_pair` matrix, `classify_witness_chronology`, and
3-axis parallel `rhetorical_stance` resolution.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import unittest

import run_affected_checks as rac
from smlib.catalog import NODE_CATALOG
from smlib.chronology import classify_witness_chronology
from smlib.cross_year import is_calendar_bridge_pair
from smlib.hebrew_norm import (
    core_hebrew_stem,
    int_to_hebrew_gematria,
    is_valid_proclitic_prefix,
    norm_client_query,
    norm_quotes,
    norm_search_text,
)
from smlib.hebrew_text import build_raw_to_pointed_map, is_hebrew_combining_mark, strip_diacritics
from smlib.print_parity_apparatus import classify_parallel_three_axes
from smlib.works_registry import infer_source_provider_from_url

REPO_ROOT = Path(__file__).resolve().parents[2]

NODE_DRIVER = """
import fs from "node:fs";
import { normSearchHebrew, tokenizeClientQuery } from "./web/search-matcher.ts";
import { inferSourceProviderFromUrl } from "./web/src/i18n/strings.ts";
import { detectCalendarBridgePair } from "./web/src/lib/crossYearMatrix.ts";
import {
  coreHebrewStem,
  isValidProcliticPrefix,
  stripHebrewDiacritics,
} from "./web/src/lib/diyukDiff.ts";
import { inferChronologyTier } from "./web/src/lib/graphQuery.ts";
import { resolveParallelStance } from "./web/src/lib/printParityTaxonomy.ts";
import { normalizeHebrewLookupKey } from "./web/src/lib/masterLookup.ts";
import { extractHebrewConsonants } from "./web/src/reader/blueprintDomMapper.ts";
import { getCitationSealStatus } from "./web/src/utils/sealStatus.ts";
import { stripNikudStr } from "./web/src/utils/format.ts";
import { buildRawToPointedMap, isHebrewCombiningMark, normalizeHebrewQuotes } from "./web/hebrew-text.ts";
import { intToGematria, isExternalRef } from "./web/ui-helpers.ts";

const req = JSON.parse(fs.readFileSync(0, "utf8"));
const secIds = req.sectionIds;
const bridges = [];
for (const a of secIds) {
  for (const b of secIds) {
    if (detectCalendarBridgePair(a, b).isBridge) {
      bridges.push(`${a}|${b}`);
    }
  }
}
const out = {
  bridgePairs: bridges,
  strippedDiyuk: req.diacriticSamples.map((s) => stripHebrewDiacritics(s)),
  strippedFormat: req.diacriticSamples.map((s) => stripNikudStr(s)),
  masterLookupKeys: req.masterLookupSamples.map((s) => normalizeHebrewLookupKey(s)),
  blueprintConsonants: req.consonantSamples.map((s) => extractHebrewConsonants(s)),
  sealStatuses: req.sealSamples.map((c) => getCitationSealStatus(c)),
  normSearchFolded: req.searchSamples.map((s) => normSearchHebrew(s, { expandAbbr: false, foldFinalsOpt: true })),
  normSearchUnfolded: req.searchSamples.map((s) => normSearchHebrew(s, { expandAbbr: false, foldFinalsOpt: false })),
  clientQueries: req.clientQuerySamples.map((q) => tokenizeClientQuery(q)),
  coreStemsUnfolded: req.stemSamples.map((w) => coreHebrewStem(w, { foldFinals: false })),
  coreStemsFolded: req.stemSamples.map((w) => coreHebrewStem(w, { foldFinals: true })),
  procliticValid: req.procliticSamples.map((p) => isValidProcliticPrefix(p)),
  gematria: req.gematriaSamples.map((n) => intToGematria(n)),
  providers: req.providerSamples.map((p) => inferSourceProviderFromUrl(p.provider, p.url)),
  chronologyTiers: req.chronologySamples.map((c) => inferChronologyTier(c.category, c.ref)),
  parallelStances: req.parallelSamples.map((p) => resolveParallelStance(p)),
  combiningMarks: req.combiningMarkSamples.map((c) => isHebrewCombiningMark(c)),
  rawToPointedMaps: req.rawToPointedSamples.map((p) => buildRawToPointedMap(p.raw, p.pointed)),
  normQuotes: req.quoteSamples.map((s) => normalizeHebrewQuotes(s)),
  externalRefFlags: req.externalRefSamples.map((s) => isExternalRef(s)),
};
process.stdout.write(JSON.stringify(out));
"""


def _node_major_version(exe: str) -> int:
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5, check=False).stdout.strip()
        if out.startswith("v"):
            return int(out[1:].split(".", 1)[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0
    return 0


def _resolve_node_binary() -> str:
    local_node24 = Path.home() / ".local" / "node24" / "bin" / "node"
    resolved = rac._resolve_node_exe("node")
    if _node_major_version(resolved) >= 22:
        return resolved
    if local_node24.is_file() and _node_major_version(str(local_node24)) >= 22:
        return str(local_node24)
    return resolved


class TestTypeScriptPythonGoldenParity(unittest.TestCase):
    def test_cross_language_logic_parity_via_batched_node_subprocess(self) -> None:
        section_ids = [row[0] for row in NODE_CATALOG.values()]
        diacritic_samples = [
            "וַיֹּאמֶר־לוֹ אֱלֹהִים יְהִי־אוֹר׃",
            "בְּרֵאשִׁית בָּרָא אֱלֹהִים ׀ אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ׃",
            "וַיְהִי בִּנְסֹעַ הָאָרֹן׆ וַיֹּאמֶר מֹשֶׁה",
            "אבני־נזר או״ח סי׳ ל״ד",
            "‫וַיֹּאמֶר‬ ⁧שְׁמַע⁩ ‏יִשְׂרָאֵל﻿",
        ]
        master_lookup_samples = [
            "אבני־נזר",
            "אֲבְנֵי־נֵזֶר",
            "שם־משמואל",
        ]
        consonant_samples = [
            "ﭏֹהִים א² בְּרֵאשִׁית",
            "וַיֵּשֶׁב יַעֲקֹב",
        ]
        seal_samples = [
            {
                "citation_id": "c1",
                "seg_index": 1,
                "canonical_excerpt_he": "בראשית ברא",
                "source_text_available": True,
                "verification": {"status": "unconfirmed_marked_circle", "method": "blind_agent"},
            },
            {
                "citation_id": "c2",
                "seg_index": 1,
                "canonical_excerpt_he": "בראשית ברא",
                "source_text_available": True,
                "verification": {"status": "confirmed", "method": "deterministic_ngram"},
            },
        ]
        search_samples = [
            "וַיֹּאמֶר־לוֹ ה' אֱלֹקִים יְהִי־אוֹר׃",
            "בְּרֵאשִׁית בָּרָא אֱלֹהִים ׀ אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ׃",
            "וַיְהִי בִּנְסֹעַ הָאָרֹן׆ וַיֹּאמֶר מֹשֶׁה קוּמָה יְיָ",
            "מֶלֶךְ עוֹלָם צַדִּיק וְיָשָׁר בְּתוֹךְ עַמּוֹ",
        ]
        client_query_samples = [
            'רש"י ורמב"ן על בראשית ל"ז:א\'',
            'זוה"ק ח"א דף ק"פ ע"א',
            'מהר"ל מפראג — נר מצוה',
            'רש"י על התורה',
            'ובש"ס שבת כ״א ע״ב',
            'ובאדה"ר קודם החטא',
            'שבחז"ל מצינו במדרש',
            "ה' אלקים אמת",
            "לכשיהי' בחי' אור",
        ]
        stem_samples = [
            "ובהתכללותם",
            "ובמשפטים",
            "ומשתתפים",
            "והשתלשלותם",
            "מתקדשין",
            "נתבררו",
            "מדרגותיהם",
            "נשמותיהן",
            "שבת",
            "אור",
        ]
        proclitic_samples = [
            "",
            "ב",
            "ה",
            "ו",
            "ד",
            "ש",
            "א",
            "ת",
            "וב",
            "וה",
            "מה",
            "לכ",
            "כש",
            "במ",
            "שש",
            "לכש",
            "ומה",
            "שבה",
            "דלה",
            "וכש",
            "ובמה",
            "שבהם",
        ]
        gematria_samples = list(range(1, 50)) + [
            100,
            115,
            116,
            270,
            315,
            316,
            400,
            613,
            770,
            999,
            1000,
            1001,
            1015,
            1016,
            2000,
            2115,
            5000,
            5670,
            5671,
            5674,
            5675,
            5678,
            5679,
            5680,
            5686,
            9999,
            10000,
        ]
        provider_samples = [
            {"provider": None, "url": "https://www.sefaria.org/Genesis.37.1"},
            {"provider": "sefaria", "url": "https://he.wikisource.org/wiki/%D7%A0%D7%A6%D7%97"},
            {"provider": None, "url": "https://library.dicta.org.il/book/123"},
            {"provider": None, "url": "https://wiki.jewishbooks.org.il/mediawiki/index.php"},
            {"provider": None, "url": "https://github.com/Sivan22/otzaria"},
            {"provider": None, "url": "https://tashma.jewishoffice.co.il/book/42"},
            {"provider": None, "url": "https://mg.alhatorah.org/Full/Bereshit/37.1"},
            {"provider": None, "url": "https://hebrewbooks.org/14231"},
            {"provider": None, "url": "https://chabadlibrary.org/books/1"},
            {"provider": None, "url": "https://www.daat.ac.il/daat/tanach/raba1/1.htm"},
            {"provider": None, "url": "https://benyehuda.org/read/1234"},
            {"provider": None, "url": "https://opensiddur.org/prayers/"},
            {"provider": "dicta", "url": None},
            {"provider": "wikisource", "url": None},
            {"provider": "external", "url": None},
            {"provider": "curated", "url": None},
            {"provider": "sefaria", "url": "Otzaria:אבני נזר#12"},
            {"provider": "unavailable", "url": "Curated:שם משמואל"},
            {"provider": "unavailable", "url": ""},
        ]
        chronology_samples = [
            {"category": "tanach", "ref": "Genesis 37:1"},
            {"category": "bavli", "ref": "Shabbat 21b:2"},
            {"category": "midrash_aggadah", "ref": "Bereishit Rabbah 84:1"},
            {"category": "midrash_aggadah", "ref": "Yalkut Shimoni on Torah 141:1"},
            {"category": "zohar_kabbalah", "ref": "Zohar 1:180a"},
            {"category": "zohar_kabbalah", "ref": "Etz Chaim 1:1"},
            {"category": "rishonim", "ref": "Ramban on Genesis 37:1:1"},
            {"category": "rishonim", "ref": "Tosafot on Shabbat 21b:1:1"},
            {"category": "unmapped_custom", "ref": "Otzaria:ספר חדש#1"},
            {"category": "maharal", "ref": "Ner Mitzvah 1:1"},
            {"category": "acharonim_chassidus", "ref": "Or HaChaim on Genesis 37:2:1"},
            {"category": "acharonim_chassidus", "ref": "Sefat Emet, Genesis, Vayeshev 5631"},
            {"category": "shem_mishmuel", "ref": "Shem MiShmuel, Vayeshev 1:1"},
        ]
        parallel_samples = [
            {
                "parallel_id": "p1",
                "seg_index": 1,
                "rhetorical_stance": "plugta_counter_thesis",
                "target_work": {"sefer_he": "שפת אמת", "intellectual_stream": "kotzk_gur_peshischa"},
                "sefaria_ref": "Sefat Emet 1",
                "display_ref_he": "שפת אמת",
            },
            {
                "parallel_id": "p2",
                "seg_index": 1,
                "target_work": {
                    "sefer_he": "תולדות השפת אמת",
                    "intellectual_stream": "kotzk_gur_peshischa",
                    "reliability": "biographical_tradition",
                },
                "sefaria_ref": "Otzaria:תולדות#1",
                "display_ref_he": "תולדות",
            },
            {
                "parallel_id": "p3",
                "seg_index": 1,
                "target_work": {"sefer_he": "אבני נזר", "intellectual_stream": "sochatchov_avnei_nezer"},
                "sefaria_ref": "Otzaria:אבני נזר#34",
                "display_ref_he": "אבני נזר",
                "relationship_type": "complementary_angle",
            },
            {
                "parallel_id": "p4",
                "seg_index": 1,
                "target_work": {"sefer_he": "מגיד דבריו ליעקב", "intellectual_stream": "classic_chassidus"},
                "sefaria_ref": "Maggid 1",
                "display_ref_he": "מגיד",
                "relationship_type": "complementary_angle",
                "footnote_he": "מביא משל דומה במלך ובנו",
            },
            {
                "parallel_id": "p5",
                "seg_index": 1,
                "target_work": {"sefer_he": "שם משמואל", "intellectual_stream": "intra_shem_mishmuel"},
                "sefaria_ref": "Shem MiShmuel, Miketz 2",
                "display_ref_he": "שם משמואל",
            },
            {
                "parallel_id": "p6",
                "seg_index": 1,
                "target_work": {"sefer_he": "שפת אמת", "intellectual_stream": "kotzk_gur_peshischa"},
                "sefaria_ref": "Sefat Emet 2",
                "display_ref_he": "שפת אמת",
                "relationship_type": "dialectical_contrast",
                "footnote_he": "מקשה אותה קושיא ומתרץ בדרך אחרת",
            },
            {
                "parallel_id": "p7",
                "seg_index": 1,
                "target_work": {"sefer_he": "קדושת לוי", "intellectual_stream": "classic_chassidus"},
                "sefaria_ref": "Kedushat Levi 1",
                "display_ref_he": "קדושת לוי",
                "target_excerpt_he": "שמעתי ממורי הפירוש בזה",
            },
            {
                "parallel_id": "p8",
                "seg_index": 1,
                "target_work": {"sefer_he": "אור החיים", "intellectual_stream": "parshanut_aggadah"},
                "sefaria_ref": "Or HaChaim on Genesis 37:1",
                "display_ref_he": "אור החיים",
                "relationship_type": "lineage_root",
            },
            {
                "parallel_id": "p9",
                "seg_index": 1,
                "target_work": {"sefer_he": "נר מצוה", "intellectual_stream": "maharal"},
                "sefaria_ref": "Ner Mitzvah 1",
                "display_ref_he": "נר מצוה",
                "relationship_type": "lineage_root",
            },
            {
                "parallel_id": "p10",
                "seg_index": 1,
                "target_work": {"sefer_he": "בני יששכר", "intellectual_stream": "classic_chassidus"},
                "sefaria_ref": "Bnei Yissaschar 1",
                "display_ref_he": "בני יששכר",
            },
        ]

        combining_mark_samples = [
            "",
            "א",
            "־",  # U+05BE maqaf (not combining)
            "׀",  # U+05C0 paseq (not combining)
            "׃",  # U+05C3 sof pasuq (not combining)
            "׆",  # U+05C6 nun hafukha (not combining)
            "֑",
            "ְ",
            "ָ",
            "ּ",
            "ֿ",
            "ׁ",
            "ׂ",
            "ׄ",
            "ׅ",
            "ׇ",
        ]
        raw_to_pointed_samples = [
            {
                "raw": "וישב יעקב בארץ־מגורי אביו",
                "pointed": "וַיֵּשֶׁב יַעֲקֹב בְּאֶרֶץ־מְגוּרֵי אָבִיו",
            },
            {
                "raw": 'כתיב בסה"ק שפירש"י (יח:) המפורשים',
                "pointed": 'כְּתִיב בְּסֵהַ"ק שֶׁפֵּירְשִׁ"י (יח:) הַמְפוֹרָשִׁים',
            },
            {
                "raw": "בראשית",
                "pointed": "בראשית",
            },
        ]

        node_exe = _resolve_node_binary()
        proc = subprocess.run(
            [node_exe, "--input-type=module", "-e", NODE_DRIVER],
            cwd=str(REPO_ROOT),
            input=json.dumps(
                {
                    "sectionIds": section_ids,
                    "diacriticSamples": diacritic_samples,
                    "masterLookupSamples": master_lookup_samples,
                    "consonantSamples": consonant_samples,
                    "sealSamples": seal_samples,
                    "searchSamples": search_samples,
                    "clientQuerySamples": client_query_samples,
                    "stemSamples": stem_samples,
                    "procliticSamples": proclitic_samples,
                    "gematriaSamples": gematria_samples,
                    "providerSamples": provider_samples,
                    "chronologySamples": chronology_samples,
                    "parallelSamples": parallel_samples,
                    "combiningMarkSamples": combining_mark_samples,
                    "rawToPointedSamples": raw_to_pointed_samples,
                    "quoteSamples": [
                        "רש״י ורמב”ן „בספרים‟",
                        "לכשיהי׳ בחי’ אור `אמת` ''שלום''",
                    ],
                    "externalRefSamples": [
                        "External:זוהר הקדוש",
                        "Otzaria:אבני נזר",
                        "Wikisource:גבורות ה'",
                        "Dicta:נועם אלימלך",
                        "Curated:שם משמואל",
                        "Genesis 37:1",
                        "",
                    ],
                },
                ensure_ascii=False,
            ),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
            env={**os.environ},
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"Node parity subprocess failed: {proc.stderr}")
        ts_out = json.loads(proc.stdout)

        expected_stripped = [strip_diacritics(s) for s in diacritic_samples]
        self.assertEqual(ts_out["strippedDiyuk"], expected_stripped)
        # stripNikudStr preserves 1:1 base-character UTF-16 offset indices (keeping zero-width/BiDi controls intact)
        self.assertEqual(ts_out["strippedFormat"][:4], expected_stripped[:4])
        self.assertEqual(ts_out["masterLookupKeys"], ["אבני נזר", "אבני נזר", "שם משמואל"])
        self.assertEqual(ts_out["blueprintConsonants"], ["אלהיםאבראשית", "וישביעקב"])
        self.assertEqual(ts_out["sealStatuses"], ["unavailable", "deterministic"])

        self.assertEqual(
            ts_out["normSearchFolded"],
            [norm_search_text(s, fold_finals=True) for s in search_samples],
        )
        self.assertEqual(
            ts_out["normSearchUnfolded"],
            [norm_search_text(s, fold_finals=False) for s in search_samples],
        )
        self.assertEqual(
            ts_out["clientQueries"],
            [norm_client_query(q) for q in client_query_samples],
        )
        self.assertEqual(
            ts_out["coreStemsUnfolded"],
            [core_hebrew_stem(w, fold_finals=False) for w in stem_samples],
        )
        self.assertEqual(
            ts_out["coreStemsFolded"],
            [core_hebrew_stem(w, fold_finals=True) for s in [stem_samples] for w in s],
        )
        self.assertEqual(
            ts_out["procliticValid"],
            [is_valid_proclitic_prefix(p) for p in proclitic_samples],
        )
        self.assertEqual(
            ts_out["gematria"],
            [int_to_hebrew_gematria(n) for n in gematria_samples],
        )
        self.assertEqual(
            ts_out["providers"],
            [infer_source_provider_from_url(p["provider"], p["url"]) for p in provider_samples],
        )
        self.assertEqual(
            ts_out["chronologyTiers"],
            [classify_witness_chronology(c["ref"], c["category"])[0] for c in chronology_samples],
        )
        self.assertEqual(
            ts_out["parallelStances"],
            [classify_parallel_three_axes(p, {"section_id": "vayeshev"})[1] for p in parallel_samples],
        )
        expected_bridges = [f"{a}|{b}" for a in section_ids for b in section_ids if is_calendar_bridge_pair(a, b)]
        self.assertEqual(ts_out["bridgePairs"], expected_bridges)
        self.assertEqual(
            ts_out["combiningMarks"],
            [is_hebrew_combining_mark(ch) for ch in combining_mark_samples],
        )
        self.assertEqual(
            ts_out["rawToPointedMaps"],
            [list(build_raw_to_pointed_map(p["raw"], p["pointed"])) for p in raw_to_pointed_samples],
        )
        quote_samples = [
            "רש״י ורמב”ן „בספרים‟",
            "לכשיהי׳ בחי’ אור `אמת` ''שלום''",
        ]
        self.assertEqual(ts_out["normQuotes"], [norm_quotes(s) for s in quote_samples])
        self.assertEqual(
            ts_out["externalRefFlags"],
            [True, True, True, True, True, False, False],
        )


if __name__ == "__main__":
    unittest.main()
