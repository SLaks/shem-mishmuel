import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  ERA_LABELS_EN,
  HISTORICAL_NOTES_EN,
  UI_STRINGS,
  inferSourceProviderFromUrl,
  openExternalSourceLabelUi,
  sectionTitleUi,
  yearDisplayUi,
} from "../../web/src/i18n/strings.ts";
import {
  CALENDAR_BRIDGE_FAMILIES,
  HISTORICAL_ERA_BANDS,
  compileCrossYearMatrix,
} from "../../web/src/lib/crossYearMatrix.ts";
import { buildCompassEgoGraph, compileGraphTopology } from "../../web/src/lib/graphQuery.ts";
import { SAMPLE_MAAMAR } from "./fixtures/sampleMaamar.ts";

describe("Hebrew Parsha/Moed & Hebrew Year invariance across HE and EN UI modes", () => {
  it("keeps Parsha and Moed titles in Hebrew across both Hebrew and English modes, including normalized maamar/underscore slugs", () => {
    assert.equal(sectionTitleUi("he", "vayeshev", ""), "פרשת וישב");
    assert.equal(sectionTitleUi("en", "vayeshev", ""), "פרשת וישב");
    assert.equal(sectionTitleUi("en", "vayeshev-5671-01", ""), "פרשת וישב");
    assert.equal(sectionTitleUi("en", "ki_tisa", ""), "פרשת כי תשא");
    assert.equal(sectionTitleUi("en", "vaetchanan", ""), "פרשת ואתחנן");
    assert.equal(sectionTitleUi("en", "chanukah", ""), "חנוכה");
    assert.equal(sectionTitleUi("en", "shekalim", ""), "פרשת שקלים");
    assert.equal(sectionTitleUi("en", "rosh_chodesh_teves", ""), "ראש חודש טבת");
    // Non-parsha general apparatus sections still localize in English
    assert.equal(sectionTitleUi("en", "introduction", ""), "Introduction");
    assert.equal(sectionTitleUi("en", "likutim", ""), "Likutim (Addenda)");
  });

  it("keeps Shem MiShmuel calendar years in Hebrew across yearDisplayUi, folioSecYear, river/era labels, and cross-year matrix fallbacks", () => {
    assert.equal(yearDisplayUi("he", 'תרע"א', 5671), 'תער"א');
    assert.equal(yearDisplayUi("en", 'תרע"א', 5671), 'תער"א');
    assert.equal(yearDisplayUi("en", "", 5677), "עזר״ת");
    assert.equal(yearDisplayUi("en", "", 5680), "תר״פ");

    assert.equal(
      UI_STRINGS.en.folioSecYear("פרשת וישב", 'תרע"ב', "פרשת וישב", 5672),
      'פרשת וישב · תער"ב',
    );
    assert.equal(
      UI_STRINGS.en.folioSecYear("פרשת מקץ", "", "פרשת מקץ", 5679),
      "פרשת מקץ · עטר״ת",
    );

    assert.doesNotMatch(UI_STRINGS.en.riverHeading, /56[78]\d/);
    assert.doesNotMatch(UI_STRINGS.en.riverEraSochatchov, /56[78]\d/);
    assert.doesNotMatch(UI_STRINGS.en.riverEraLodz, /56[78]\d/);
    assert.doesNotMatch(UI_STRINGS.en.riverEraOtwock, /56[78]\d/);
    for (const lbl of Object.values(ERA_LABELS_EN)) {
      assert.doesNotMatch(lbl, /56[78]\d/);
    }
    for (const note of Object.values(HISTORICAL_NOTES_EN)) {
      assert.doesNotMatch(note, /56[78]\d/);
    }
    for (const band of HISTORICAL_ERA_BANDS) {
      assert.doesNotMatch(band.labelEn, /56[78]\d/);
    }
    for (const fam of CALENDAR_BRIDGE_FAMILIES) {
      assert.match(fam.labelEn, /[\u05D0-\u05EA]/);
    }

    const parsed = compileCrossYearMatrix({
      groups: [
        {
          group_id: "cy-test",
          title_he: "בדיקה",
          rows: [
            { maamar_id: "vayeshev-5671-01", section_id: "vayeshev", year_num: 5671 },
            { maamar_id: "vayeshev-5677-01", section_id: "vayeshev", year_num: 5677 },
          ],
        },
      ],
    });
    const firstGroup = parsed.groups[0];
    assert.ok(firstGroup !== undefined);
    assert.equal(firstGroup.rows[0]?.yearHe, "תער״א");
    assert.equal(firstGroup.rows[1]?.yearHe, "עזר״ת");
  });

  it("removes stale pilot-only scope wording from page titles and wraps RTL numeric ranges in BiDi isolates", () => {
    assert.doesNotMatch(UI_STRINGS.he.pageTitle, /וישב וחנוכה/);
    assert.doesNotMatch(UI_STRINGS.en.pageTitle, /וישב/);
    assert.match(UI_STRINGS.en.pageTitle, /Shem MiShmuel$/);
    const highFreqLabel = UI_STRINGS.he.topicsFrequencyLabels["high"] ?? "";
    const fourPlusYearsLabel = UI_STRINGS.he.topicsYearCountLabels["four_plus"] ?? "";
    assert.ok(highFreqLabel.includes("\u2066(4+)\u2069"));
    assert.ok(fourPlusYearsLabel.includes("\u20664+\u2069"));
  });
});

describe("External provider URL inference & localized link labels", () => {
  it("infers Wikisource, Dicta, JewishBooks, Otzaria, and Sefaria accurately from URLs", () => {
    assert.equal(
      inferSourceProviderFromUrl(undefined, "https://he.wikisource.org/wiki/%D7%A0%D7%A6%D7%97"),
      "wikisource_he",
    );
    assert.equal(
      inferSourceProviderFromUrl("sefaria", "https://library.dicta.org.il/book/123"),
      "dicta_library",
    );
    assert.equal(
      inferSourceProviderFromUrl(undefined, "https://wiki.jewishbooks.org.il/mediawiki/index.php"),
      "jewishbooks",
    );
    assert.equal(
      inferSourceProviderFromUrl(undefined, "https://www.sefaria.org/Genesis.37.1"),
      "sefaria",
    );

    assert.equal(
      openExternalSourceLabelUi("en", undefined, "https://www.sefaria.org/Genesis.37.1", true),
      "Open on Sefaria ↗",
    );
    assert.match(
      openExternalSourceLabelUi("en", undefined, "https://he.wikisource.org/wiki/Test", true),
      /Wikisource/,
    );
    assert.doesNotMatch(
      openExternalSourceLabelUi("he", "dicta_library", "https://library.dicta.org.il/book/1", true),
      /ספריא/,
    );
  });
});

describe("Compass 4-quadrant routing & cross-quadrant deduplication", () => {
  it("routes classical Tier 1-5 works/authors to topRoots and deduplicates source: vs src: nodes across quadrants", () => {
    const topo = compileGraphTopology({
      total_maamarim: 10,
      nodes: [
        {
          idx: 0,
          node_id: SAMPLE_MAAMAR.maamar_id,
          kind: "Maamar",
          label_he: "יוסף הצדיק",
          year: 5671,
          df: 1,
        },
        {
          idx: 1,
          node_id: "work:maharal_ner_mitzvah",
          kind: "Work",
          label_he: "נר מצוה למהר״ל",
          tier: 5,
          year: 1599,
          df: 2,
        },
        {
          idx: 2,
          node_id: "work:avnei_nezer",
          kind: "Work",
          label_he: "אבני נזר",
          tier: 6,
          year: 1895,
          df: 2,
        },
        {
          idx: 3,
          node_id: "source:Genesis 37:1",
          kind: "CanonicalSource",
          label_he: "בראשית ל״ז:א׳",
          sefaria_ref: "Genesis 37:1",
          tier: 1,
          df: 1,
        },
      ],
      edges: [
        { src: 0, dst: 1, kind: "work_lineage", verified: true },
        { src: 0, dst: 2, kind: "work_lineage", verified: true },
        { src: 0, dst: 3, kind: "quotes_verbatim_corroboration", verified: true },
      ],
    });

    const ego = buildCompassEgoGraph(topo, SAMPLE_MAAMAR.maamar_id, { maamar: SAMPLE_MAAMAR });
    assert.ok(
      ego.top.some((n) => n.labelHe === "נר מצוה למהר״ל"),
      "Tier 5 Maharal work should sit in top roots",
    );
    assert.ok(
      !ego.right.some((n) => n.labelHe === "נר מצוה למהר״ל"),
      "Classical work must not leak to right predecessors",
    );
    assert.ok(
      ego.right.some((n) => n.labelHe === "אבני נזר"),
      "Tier 6 Avnei Nezer work stays in right predecessors",
    );

    const gen37Matches = [...ego.top, ...ego.right, ...ego.left, ...ego.bottom].filter(
      (n) => n.sefariaRef === "Genesis 37:1",
    );
    assert.equal(
      gen37Matches.length,
      1,
      "Duplicate topology source: and shard src: refs must deduplicate",
    );
  });
});
