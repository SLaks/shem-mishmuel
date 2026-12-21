import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  CONSTELLATION_H,
  CONSTELLATION_W,
  computeConstellationLayout,
} from "../../web/src/lib/constellationLayout.ts";
import type { GraphNodeRelatedNodeLink } from "../../web/src/lib/graphNodeDetail.ts";
import { resolveMasterIdForText } from "../../web/src/lib/masterLookup.ts";
import {
  buildSourcesLocusMap,
  lookupSourceLocus,
  lookupSourceSnippet,
} from "../../web/src/lib/sourceSnippetLookup.ts";
import type { SourcesDocument } from "../../web/src/types/corpus.ts";

describe("sourceSnippetLookup", () => {
  const doc: SourcesDocument = {
    schema_version: "1.0.0",
    corpora: [
      {
        corpus_id: "tanach",
        title_he: 'תנ"ך',
        order: 1,
        books: [
          {
            book_slug: "genesis",
            title_he: "בראשית",
            canonical_order: 1,
            loci: [
              {
                sefaria_ref: "Genesis 1:1",
                display_ref_he: "בראשית א׳:א׳",
                canonical_snippet_he: "בְּרֵאשִׁית בָּרָא אֱלֹהִים",
                appearances: [],
              },
              {
                sefaria_ref: "Shabbat 21b",
                display_ref_he: "שבת כ״א ע״ב",
                canonical_snippet_he: "מאי חנוכה דתנו רבנן",
                appearances: [],
              },
            ],
          },
        ],
      },
    ],
  };

  it("memoizes locus map per document instance and resolves exact refs", () => {
    const map1 = buildSourcesLocusMap(doc);
    const map2 = buildSourcesLocusMap(doc);
    assert.equal(map1, map2);
    assert.equal(
      lookupSourceSnippet(doc, "Genesis 1:1"),
      "בְּרֵאשִׁית בָּרָא אֱלֹהִים",
    );
  });

  it("falls back to parent ref when trailing pinpoint segment is absent", () => {
    const locus = lookupSourceLocus(doc, "Shabbat 21b:5");
    assert.ok(locus !== undefined);
    assert.equal(locus.sefaria_ref, "Shabbat 21b");
    assert.equal(locus.canonical_snippet_he, "מאי חנוכה דתנו רבנן");
  });

  it("returns undefined for missing or blank refs", () => {
    assert.equal(lookupSourceSnippet(doc, "Unknown 99:99"), undefined);
    assert.equal(lookupSourceSnippet(doc, "  "), undefined);
    assert.equal(lookupSourceSnippet(null, "Genesis 1:1"), undefined);
  });
});

describe("masterLookup", () => {
  it("resolves all canonical Chassidic dynasty masters and observed spelling variants", () => {
    assert.equal(resolveMasterIdForText("רבי אברהם בורנשטיין מסוכטשוב"), "avnei_nezer");
    assert.equal(resolveMasterIdForText("אבני נזר אורח חיים"), "avnei_nezer");
    assert.equal(resolveMasterIdForText("רבי שמואל בורנשטיין מסוכטשוב"), "shem_mishmuel");
    assert.equal(resolveMasterIdForText("רבי יהודה אריה ליב אלתר מגור"), "sfas_emes");
    assert.equal(resolveMasterIdForText("רבי יהודה אריה לייב אלתר מגור"), "sfas_emes");
    assert.equal(resolveMasterIdForText("רבי יצחק מאיר אלתר מגור"), "chiddushei_harim");
    assert.equal(resolveMasterIdForText("רבי מרדכי יוסף ליינר מאיזביצא"), "mei_hashiloach");
    assert.equal(resolveMasterIdForText("רבי מרדכי יוסף ליינר מאיזביצה"), "mei_hashiloach");
    assert.equal(resolveMasterIdForText("רבי מנחם מנדל מקוצק (ליקוטי אמרות)"), "kotzker_rebbe");
    assert.equal(resolveMasterIdForText('מהר"ל מפראג'), "maharal");
    assert.equal(resolveMasterIdForText('מקובלים / האריז"ל'), "arizal");
    assert.equal(resolveMasterIdForText("הבעל שם טוב"), "besht");
    assert.equal(resolveMasterIdForText("המגיד ממזריטש"), "maggid_mezritch");
    assert.equal(resolveMasterIdForText("החוזה מלובלין"), "chozeh_lublin");
    assert.equal(resolveMasterIdForText("היהודי הקדוש מפשיסחא"), "yehudi_hakadosh");
    assert.equal(resolveMasterIdForText("רבי שמחה בונים מפשיסחא"), "simcha_bunim");
  });

  it("rejects unrelated scholars and ambiguous multi-master attributions", () => {
    assert.equal(resolveMasterIdForText("המגיד מדובנא"), null);
    assert.equal(resolveMasterIdForText("המגיד מקוזניץ"), null);
    assert.equal(resolveMasterIdForText("רבי צדוק הכהן מלובלין"), null);
    assert.equal(resolveMasterIdForText("רבי יעקב ליינר מאיזביצא"), null);
    assert.equal(resolveMasterIdForText('רבי שמואל אליעזר איידלס (מהרש"א)'), null);
    assert.equal(resolveMasterIdForText("הבעל שם טוב והמגיד ממזריטש"), null);
    assert.equal(resolveMasterIdForText("שני לוחות הברית, עשרת הדברות, מסכת חולין, נר מצוה י׳"), null);
    assert.equal(resolveMasterIdForText("שני לוחות הברית, שער האותיות, אות א' אמת ואמונה ל״ו"), null);
    assert.equal(resolveMasterIdForText("תפארת ישראל"), null);
    assert.equal(resolveMasterIdForText("נר מצוה"), null);
    assert.equal(resolveMasterIdForText("אמת ואמונה"), null);
    assert.equal(resolveMasterIdForText('רש"י'), null);
    assert.equal(resolveMasterIdForText(""), null);
  });
});

describe("computeConstellationLayout", () => {
  const sampleNodes: readonly GraphNodeRelatedNodeLink[] = Array.from(
    { length: 16 },
    (_, i) => ({
      nodeId: `node-${String(i)}`,
      kind:
        i < 5
          ? "Topic"
          : i < 9
            ? "Kushya"
            : i < 12
              ? "Mashal"
              : "HalachaBridge",
      labelHe: `מושג ${String(i)}`,
      sharedCount: i % 3 === 0 ? 3 : 1,
      score: 16 - i,
      ...(i < 3 ? { viaLabelHe: "מאמר משותף א׳" } : {}),
    }),
  );

  it("caps visible constellation nodes, preserves overflow, and keeps coordinates inside bounds", () => {
    const res = computeConstellationLayout(sampleNodes, 12);
    assert.equal(res.nodes.length, 12);
    assert.equal(res.overflowNodes.length, 4);
    assert.equal(res.sectors.length, 3);
    for (const np of res.nodes) {
      assert.ok(np.x >= 96 && np.x <= CONSTELLATION_W - 96);
      assert.ok(np.y >= 54 && np.y <= CONSTELLATION_H - 54);
      assert.ok(np.spokeD.startsWith("M "));
      assert.ok(np.spokeWidth >= 1.2 && np.spokeWidth <= 3.2);
    }
  });

  it("computes hover-only peer arcs strictly between nodes sharing viaLabelHe", () => {
    const res = computeConstellationLayout(sampleNodes, 12);
    assert.equal(res.peerArcs.length, 2);
    assert.ok(res.peerArcs.every((pa) => pa.viaLabelHe === "מאמר משותף א׳"));
  });

  it("handles empty input cleanly", () => {
    const res = computeConstellationLayout([], 12);
    assert.equal(res.nodes.length, 0);
    assert.equal(res.sectors.length, 0);
    assert.equal(res.peerArcs.length, 0);
    assert.equal(res.overflowNodes.length, 0);
  });
});
