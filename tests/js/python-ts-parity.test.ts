import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { describe, it } from "node:test";

import { normSearchHebrew, tokenizeClientQuery } from "../../web/search-matcher.ts";
import { inferSourceProviderFromUrl } from "../../web/src/i18n/strings.ts";
import { detectCalendarBridgePair } from "../../web/src/lib/crossYearMatrix.ts";
import {
  coreHebrewStem,
  isValidProcliticPrefix,
  stripHebrewDiacritics,
} from "../../web/src/lib/diyukDiff.ts";
import { inferChronologyTier } from "../../web/src/lib/graphQuery.ts";
import { resolveParallelStance } from "../../web/src/lib/printParityTaxonomy.ts";
import type { Parallel } from "../../web/src/types/corpus.ts";
import { stripNikudStr } from "../../web/src/utils/format.ts";
import { intToGematria } from "../../web/ui-helpers.ts";

interface ChronologyVector {
  readonly category: string;
  readonly ref: string;
}

interface ProviderVector {
  readonly provider: string | null | undefined;
  readonly url: string | null;
}

interface PythonParityResponse {
  readonly sectionIds: readonly string[];
  readonly bridgePairs: readonly string[];
  readonly strippedDiacritics: readonly string[];
  readonly normSearchFolded: readonly string[];
  readonly normSearchUnfolded: readonly string[];
  readonly clientQueries: readonly unknown[];
  readonly coreStemsUnfolded: readonly string[];
  readonly coreStemsFolded: readonly string[];
  readonly procliticValid: readonly boolean[];
  readonly gematria: readonly string[];
  readonly providers: readonly string[];
  readonly chronologyTiers: readonly number[];
  readonly parallelStances: readonly string[];
}

const PYTHON_DRIVER = [
  "import json, sys",
  "from smlib.catalog import NODE_CATALOG",
  "from smlib.chronology import classify_witness_chronology",
  "from smlib.cross_year import is_calendar_bridge_pair",
  "from smlib.hebrew_norm import (",
  "    core_hebrew_stem,",
  "    int_to_hebrew_gematria,",
  "    is_valid_proclitic_prefix,",
  "    norm_client_query,",
  "    norm_search_text,",
  ")",
  "from smlib.hebrew_text import strip_diacritics",
  "from smlib.print_parity_apparatus import classify_parallel_three_axes",
  "from smlib.works_registry import infer_source_provider_from_url",
  "req = json.loads(sys.stdin.read())",
  "sec_ids = [row[0] for row in NODE_CATALOG.values()]",
  "bridges = [f'{a}|{b}' for a in sec_ids for b in sec_ids if is_calendar_bridge_pair(a, b)]",
  "resp = {",
  "    'sectionIds': sec_ids,",
  "    'bridgePairs': bridges,",
  "    'strippedDiacritics': [strip_diacritics(s) for s in req['diacriticSamples']],",
  "    'normSearchFolded': [norm_search_text(s, fold_finals=True) for s in req['searchSamples']],",
  "    'normSearchUnfolded': [norm_search_text(s, fold_finals=False) for s in req['searchSamples']],",
  "    'clientQueries': [norm_client_query(q) for q in req['clientQuerySamples']],",
  "    'coreStemsUnfolded': [core_hebrew_stem(w, fold_finals=False) for w in req['stemSamples']],",
  "    'coreStemsFolded': [core_hebrew_stem(w, fold_finals=True) for w in req['stemSamples']],",
  "    'procliticValid': [is_valid_proclitic_prefix(p) for p in req['procliticSamples']],",
  "    'gematria': [int_to_hebrew_gematria(n) for n in req['gematriaSamples']],",
  "    'providers': [infer_source_provider_from_url(p.get('provider'), p.get('url')) for p in req['providerSamples']],",
  "    'chronologyTiers': [classify_witness_chronology(c['ref'], c['category'])[0] for c in req['chronologySamples']],",
  "    'parallelStances': [classify_parallel_three_axes(p, {'section_id': 'vayeshev'})[1] for p in req['parallelSamples']],",
  "}",
  "sys.stdout.write(json.dumps(resp, ensure_ascii=False))",
].join("\n");

function invokePythonGolden(payload: unknown): PythonParityResponse {
  const repoRoot = path.resolve(import.meta.dirname, "../..");
  const candidates =
    process.platform === "win32"
      ? [path.join(repoRoot, ".venv", "Scripts", "python.exe"), "python"]
      : [path.join(repoRoot, ".venv", "bin", "python"), "python3"];

  const env = {
    ...process.env,
    PYTHONPATH: path.join(repoRoot, "scripts"),
    PYTHONIOENCODING: "utf-8",
  };
  const inputJson = JSON.stringify(payload);

  for (const exe of candidates) {
    const res = spawnSync(exe, ["-c", PYTHON_DRIVER], {
      cwd: repoRoot,
      env,
      input: inputJson,
      encoding: "utf8",
      timeout: 30_000,
    });
    if (res.error !== undefined) {
      continue;
    }
    if (res.status !== 0) {
      throw new Error(`Python parity subprocess failed (${String(res.status)}): ${res.stderr}`);
    }
    return JSON.parse(res.stdout) as PythonParityResponse;
  }
  throw new Error("Could not locate Python interpreter for cross-language parity test");
}

describe("Cross-language TypeScript <-> Python golden subprocess parity", () => {
  it("matches Python smlib 1-for-1 across Hebrew normalization, gematria, providers, 68x68 calendar bridges, chronology, and parallel stances", () => {
    const diacriticSamples = [
      "וַיֹּאמֶר־לוֹ אֱלֹהִים יְהִי־אוֹר׃",
      "בְּרֵאשִׁית בָּרָא אֱלֹהִים ׀ אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ׃",
      "וַיְהִי בִּנְסֹעַ הָאָרֹן׆ וַיֹּאמֶר מֹשֶׁה",
      "אבני־נזר או״ח סי׳ ל״ד",
    ];
    const searchSamples = [
      "וַיֹּאמֶר־לוֹ ה' אֱלֹקִים יְהִי־אוֹר׃",
      "בְּרֵאשִׁית בָּרָא אֱלֹהִים ׀ אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ׃",
      "וַיְהִי בִּנְסֹעַ הָאָרֹן׆ וַיֹּאמֶר מֹשֶׁה קוּמָה יְיָ",
      "מֶלֶךְ עוֹלָם צַדִּיק וְיָשָׁר בְּתוֹךְ עַמּוֹ",
    ];
    const clientQuerySamples = [
      'רש"י ורמב"ן על בראשית ל"ז:א\'',
      'זוה"ק ח"א דף ק"פ ע"א',
      'מהר"ל מפראג — נר מצוה',
      'רש"י על התורה',
      'ובש"ס שבת כ״א ע״ב',
      'ובאדה"ר קודם החטא',
      'שבחז"ל מצינו במדרש',
      "ה' אלקים אמת",
      'לכשיהי\' בחי\' אור',
    ];
    const stemSamples = [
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
    ];
    const procliticSamples = [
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
    ];
    const gematriaSamples = [
      1, 2, 9, 10, 11, 15, 16, 17, 19, 20, 99, 100, 115, 116, 315, 400, 613, 770, 999, 1000, 1001,
      1015, 2000, 2115, 5000, 5670, 5671, 5675, 5680, 5686, 9999, 10000,
    ];
    const providerSamples: readonly ProviderVector[] = [
      { provider: null, url: "https://www.sefaria.org/Genesis.37.1" },
      { provider: "sefaria", url: "https://he.wikisource.org/wiki/%D7%A0%D7%A6%D7%97" },
      { provider: undefined, url: "https://library.dicta.org.il/book/123" },
      { provider: null, url: "https://wiki.jewishbooks.org.il/mediawiki/index.php" },
      { provider: null, url: "https://github.com/Sivan22/otzaria" },
      { provider: null, url: "https://tashma.jewishoffice.co.il/book/42" },
      { provider: null, url: "https://mg.alhatorah.org/Full/Bereshit/37.1" },
      { provider: null, url: "https://hebrewbooks.org/14231" },
      { provider: null, url: "https://chabadlibrary.org/books/1" },
      { provider: null, url: "https://www.daat.ac.il/daat/tanach/raba1/1.htm" },
      { provider: null, url: "https://benyehuda.org/read/1234" },
      { provider: null, url: "https://opensiddur.org/prayers/" },
      { provider: "dicta", url: null },
      { provider: "wikisource", url: null },
      { provider: "external", url: null },
      { provider: "curated", url: null },
      { provider: "sefaria", url: "Otzaria:אבני נזר#12" },
      { provider: "unavailable", url: "Curated:שם משמואל" },
      { provider: "unavailable", url: "" },
    ];
    const chronologySamples: readonly ChronologyVector[] = [
      { category: "tanach", ref: "Genesis 37:1" },
      { category: "bavli", ref: "Shabbat 21b:2" },
      { category: "midrash_aggadah", ref: "Bereishit Rabbah 84:1" },
      { category: "midrash_aggadah", ref: "Yalkut Shimoni on Torah 141:1" },
      { category: "zohar_kabbalah", ref: "Zohar 1:180a" },
      { category: "zohar_kabbalah", ref: "Etz Chaim 1:1" },
      { category: "rishonim", ref: "Ramban on Genesis 37:1:1" },
      { category: "rishonim", ref: "Tosafot on Shabbat 21b:1:1" },
      { category: "unmapped_custom", ref: "Otzaria:ספר חדש#1" },
      { category: "maharal", ref: "Ner Mitzvah 1:1" },
      { category: "acharonim_chassidus", ref: "Or HaChaim on Genesis 37:2:1" },
      { category: "acharonim_chassidus", ref: "Sefat Emet, Genesis, Vayeshev 5631" },
      { category: "shem_mishmuel", ref: "Shem MiShmuel, Vayeshev 1:1" },
    ];
    const parallelSamples: readonly Parallel[] = [
      {
        parallel_id: "p-explicit",
        seg_index: 1,
        rhetorical_stance: "plugta_counter_thesis",
        target_work: { sefer_he: "שפת אמת", intellectual_stream: "kotzk_gur_peshischa" },
        sefaria_ref: "Sefat Emet, Genesis, Vayeshev 1",
        display_ref_he: "שפת אמת וישב",
      },
      {
        parallel_id: "p-bio",
        seg_index: 1,
        target_work: {
          sefer_he: "תולדות השפת אמת",
          intellectual_stream: "kotzk_gur_peshischa",
          reliability: "biographical_tradition",
        },
        sefaria_ref: "Otzaria:תולדות השפת אמת#1",
        display_ref_he: "תולדות השפת אמת",
      },
      {
        parallel_id: "p-halacha",
        seg_index: 1,
        target_work: { sefer_he: "אבני נזר", intellectual_stream: "sochatchov_avnei_nezer" },
        sefaria_ref: "Otzaria:אבני נזר או״ח#34",
        display_ref_he: "אבני נזר או״ח ל״ד",
        relationship_type: "complementary_angle",
      },
      {
        parallel_id: "p-mashal",
        seg_index: 1,
        target_work: { sefer_he: "מגיד דבריו ליעקב", intellectual_stream: "classic_chassidus" },
        sefaria_ref: "Maggid Devarav LeYaakov 1",
        display_ref_he: "מגיד דבריו ליעקב",
        relationship_type: "complementary_angle",
        footnote_he: "מביא משל דומה במלך ובנו",
      },
      {
        parallel_id: "p-self",
        seg_index: 1,
        target_work: { sefer_he: "שם משמואל", intellectual_stream: "intra_shem_mishmuel" },
        sefaria_ref: "Shem MiShmuel, Miketz 2",
        display_ref_he: "שם משמואל מקץ",
        relationship_type: "complementary_angle",
      },
      {
        parallel_id: "p-alt-terutz",
        seg_index: 1,
        target_work: { sefer_he: "שפת אמת", intellectual_stream: "kotzk_gur_peshischa" },
        sefaria_ref: "Sefat Emet, Chanukah 2",
        display_ref_he: "שפת אמת חנוכה",
        relationship_type: "dialectical_contrast",
        footnote_he: "מקשה אותה קושיא ומתרץ בדרך אחרת",
      },
      {
        parallel_id: "p-oral",
        seg_index: 1,
        target_work: { sefer_he: "קדושת לוי", intellectual_stream: "classic_chassidus" },
        sefaria_ref: "Kedushat Levi, Bereshit 1",
        display_ref_he: "קדושת לוי בראשית",
        relationship_type: "complementary_angle",
        target_excerpt_he: "שמעתי ממורי הפירוש בזה",
      },
      {
        parallel_id: "p-silent-verbal",
        seg_index: 1,
        target_work: { sefer_he: "אור החיים", intellectual_stream: "parshanut_aggadah" },
        sefaria_ref: "Or HaChaim on Genesis 37:1",
        display_ref_he: "אור החיים בראשית ל״ז",
        relationship_type: "lineage_root",
      },
      {
        parallel_id: "p-yesod",
        seg_index: 1,
        target_work: { sefer_he: "נר מצוה", intellectual_stream: "maharal" },
        sefaria_ref: "Ner Mitzvah 1",
        display_ref_he: "נר מצוה למהר״ל",
        relationship_type: "lineage_root",
      },
      {
        parallel_id: "p-comp",
        seg_index: 1,
        target_work: { sefer_he: "בני יששכר", intellectual_stream: "classic_chassidus" },
        sefaria_ref: "Bnei Yissaschar, Kislev 1",
        display_ref_he: "בני יששכר כסלו",
        relationship_type: "complementary_angle",
      },
    ];

    const py = invokePythonGolden({
      diacriticSamples,
      searchSamples,
      clientQuerySamples,
      stemSamples,
      procliticSamples,
      gematriaSamples,
      providerSamples,
      chronologySamples,
      parallelSamples,
    });

    assert.deepEqual(
      diacriticSamples.map((s) => stripHebrewDiacritics(s)),
      py.strippedDiacritics,
    );
    assert.deepEqual(
      diacriticSamples.map((s) => stripNikudStr(s)),
      py.strippedDiacritics,
    );
    assert.deepEqual(
      searchSamples.map((s) => normSearchHebrew(s, { expandAbbr: false, foldFinalsOpt: true })),
      py.normSearchFolded,
    );
    assert.deepEqual(
      searchSamples.map((s) => normSearchHebrew(s, { expandAbbr: false, foldFinalsOpt: false })),
      py.normSearchUnfolded,
    );
    assert.deepEqual(
      clientQuerySamples.map((q) => tokenizeClientQuery(q)),
      py.clientQueries,
    );
    assert.deepEqual(
      stemSamples.map((w) => coreHebrewStem(w, { foldFinals: false })),
      py.coreStemsUnfolded,
    );
    assert.deepEqual(
      stemSamples.map((w) => coreHebrewStem(w, { foldFinals: true })),
      py.coreStemsFolded,
    );
    assert.deepEqual(
      procliticSamples.map((p) => isValidProcliticPrefix(p)),
      py.procliticValid,
    );
    assert.deepEqual(
      gematriaSamples.map((n) => intToGematria(n)),
      py.gematria,
    );
    assert.deepEqual(
      providerSamples.map((p) => inferSourceProviderFromUrl(p.provider, p.url)),
      py.providers,
    );
    assert.deepEqual(
      chronologySamples.map((c) => inferChronologyTier(c.category, c.ref)),
      py.chronologyTiers,
    );
    assert.deepEqual(
      parallelSamples.map((p) => resolveParallelStance(p)),
      py.parallelStances,
    );

    // Exhaustive 68 x 68 = 4,624 canonical section-pair calendar bridge matrix
    assert.equal(py.sectionIds.length, 68);
    const tsBridges: string[] = [];
    for (const a of py.sectionIds) {
      for (const b of py.sectionIds) {
        if (detectCalendarBridgePair(a, b).isBridge) {
          tsBridges.push(`${a}|${b}`);
        }
      }
    }
    assert.deepEqual(tsBridges, py.bridgePairs);
  });
});
