import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { getUiStrings, graphNodeKindLabel } from "../../web/src/i18n/strings.ts";
import { buildAuthorWorkProfile, resolveAuthorWorkNode } from "../../web/src/lib/authorWorkLookup.ts";
import {
  CONSTELLATION_H,
  CONSTELLATION_W,
  computeConstellationLayout,
} from "../../web/src/lib/constellationLayout.ts";
import type { GraphNodeRelatedNodeLink } from "../../web/src/lib/graphNodeDetail.ts";
import {
  buildLineageTriadGenealogyRoots,
  type CompiledGraphIndex,
} from "../../web/src/lib/graphQuery.ts";
import {
  resolveAllMasterIdsForText,
  resolveMasterIdForText,
} from "../../web/src/lib/masterLookup.ts";
import {
  buildSourcesLocusMap,
  lookupSourceLocus,
  lookupSourceSnippet,
} from "../../web/src/lib/sourceSnippetLookup.ts";
import type { GraphDocument, SourcesDocument } from "../../web/src/types/corpus.ts";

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

describe("resolveAllMasterIdsForText & authorWorkLookup", () => {
  const miniIndex: CompiledGraphIndex = {
    totalMaamarim: 2,
    nodes: [
      { idx: 0, id: "author:rav_tzadok", kind: "Author", labelHe: "רבי צדוק הכהן מלובלין", df: 8, year: 1900, tier: 6, court: "lublin_izhbitz", centrality: 0.5 },
      { idx: 1, id: "author:beer_mayim_chaim", kind: "Author", labelHe: "רבי חיים טירר מצ'רנוביץ", df: 3, year: 1816, tier: 6, centrality: 0.3 },
      { idx: 2, id: "work:pri_tzaddik", kind: "Work", labelHe: "פרי צדיק", df: 8, year: 1900, tier: 6, stream: "izhbitz_radzin_lublin", centrality: 0.4 },
      { idx: 3, id: "source:Genesis 1:1", kind: "CanonicalSource", labelHe: "בראשית א׳:א׳", df: 5, sefariaRef: "Genesis 1:1", centrality: 0.2 },
      { idx: 4, id: "maamar:vayeshev-5671-01", kind: "Maamar", labelHe: "יוסף כבחינת שבת", df: 4, centrality: 0.6 },
    ],
    edges: [
      { sourceIdx: 0, targetIdx: 2, kind: "author_of", weight: 1, verified: true },
      { sourceIdx: 3, targetIdx: 2, kind: "work_lineage", weight: 1, verified: true },
      { sourceIdx: 4, targetIdx: 3, kind: "quotes_verbatim_corroboration", weight: 1, verified: true },
    ],
    nodeById: new Map(),
    outgoingByIdx: [[], [], [], [], []],
    incomingByIdx: [[], [], [], [], []],
  };
  const nodeById = new Map(miniIndex.nodes.map((n) => [n.id, n]));
  const outIdx = miniIndex.nodes.map(() => [] as (typeof miniIndex.edges)[number][]);
  const inIdx = miniIndex.nodes.map(() => [] as (typeof miniIndex.edges)[number][]);
  for (const e of miniIndex.edges) {
    outIdx[e.sourceIdx]?.push(e);
    inIdx[e.targetIdx]?.push(e);
  }
  const index: CompiledGraphIndex = {
    ...miniIndex,
    nodeById,
    outgoingByIdx: outIdx,
    incomingByIdx: inIdx,
  };

  const graphDoc: GraphDocument = {
    schema_version: "1.0.0",
    lineage_triads: [
      {
        triad_id: "trd-1",
        maamar_id: "vayeshev-5671-01",
        parsha_id: "vayeshev",
        title_he: "יוסף כבחינת שבת",
        root_nodes: [
          {
            target_sefer_he: "מראה יחזקאל על התורה",
            author_he: "רבי יחזקאל פנט",
            sefaria_ref: "Mareh Yechezkel on Torah, Vayera 13",
            display_ref_he: "מראה יחזקאל, וירא י״ג",
            one_line_note_he: "ביאור קצר על העניין",
          },
        ],
        avnei_nezer_nodes: [],
        synthesis_summary_he: "סיכום השושלת",
      },
    ],
  };

  it("extracts both dynasty masters from compound attribution labels", () => {
    assert.deepEqual(
      [...resolveAllMasterIdsForText("הבעל שם טוב והמגיד ממזריטש")].sort(),
      ["besht", "maggid_mezritch"],
    );
  });

  it("resolves exact and observed variant author labels without false matches", () => {
    assert.equal(
      resolveAuthorWorkNode(index, { kind: "Author", labelHe: "רבי צדוק הכהן מלובלין" })?.id,
      "author:rav_tzadok",
    );
    assert.equal(
      resolveAuthorWorkNode(index, { kind: "Author", labelHe: "רבי חיים מצ'רנוביץ" })?.id,
      "author:beer_mayim_chaim",
    );
    assert.equal(
      resolveAuthorWorkNode(index, { kind: "Author", labelHe: "רבי יחזקאל פנט" }),
      null,
    );
  });

  it("builds connected graph profile and triad fallback profile cleanly", () => {
    const tzadok = buildAuthorWorkProfile(index, graphDoc, {
      id: "aw:rav_tzadok",
      kind: "Author",
      labelHe: "רבי צדוק הכהן מלובלין",
    });
    assert.equal(tzadok.linkedWorks[0]?.labelHe, "פרי צדיק");
    assert.equal(tzadok.linkedSources[0]?.sefariaRef, "Genesis 1:1");
    assert.equal(tzadok.linkedDiscourses[0]?.maamarId, "vayeshev-5671-01");

    const panet = buildAuthorWorkProfile(index, graphDoc, {
      id: "aw:panet",
      kind: "Author",
      labelHe: "רבי יחזקאל פנט",
    });
    assert.equal(panet.linkedWorks[0]?.labelHe, "מראה יחזקאל על התורה");
    assert.equal(panet.linkedSources[0]?.sefariaRef, "Mareh Yechezkel on Torah, Vayera 13");
    assert.deepEqual(panet.notesHe, ["ביאור קצר על העניין"]);
  });

  it("preserves author, work, and ref metadata in buildLineageTriadGenealogyRoots", () => {
    const roots = buildLineageTriadGenealogyRoots(graphDoc);
    assert.equal(roots.length, 1);
    const root = roots[0];
    assert.ok(root !== undefined);
    assert.equal(root.authorHe, "רבי יחזקאל פנט");
    assert.equal(root.workLabelHe, "מראה יחזקאל על התורה");
    assert.equal(root.sefariaRef, "Mareh Yechezkel on Torah, Vayera 13");
    assert.equal(root.children[0]?.authorHe, "אבני נזר");
  });

  it("formats all 33 topology edge kinds and node kinds with zero underscores", () => {
    const edgeKinds = [
      "cross_year_evolution",
      "reinterprets_or_supports",
      "transmits_via_intermediary",
      "quotes_verbatim_corroboration",
      "resolves_contradiction_with",
      "echoes_without_naming",
      "parallel_iyun",
      "interprets_via_angle",
      "shares_topic",
      "raises_kushya",
      "parallel_ayen_od",
      "calendar_bridge",
      "targets_with_kushya",
      "shares_motif",
      "extracts_verbal_diyuk",
      "halacha_bridge",
      "self_ref",
      "uses_mashal",
      "work_lineage",
      "expounds_angle",
      "author_of",
      "court_member",
      "angle_on_source",
      "kushya_anchors_source",
      "motif_witness",
      "resolves_tension",
      "builds_on_avnei_nezer",
      "extends_maharal",
      "transfers_halachic_operator",
      "reinterprets_pasuk_via",
      "contrasts_with",
      "co_develops",
      "evolves_into",
    ];
    for (const lang of ["he", "en"] as const) {
      const dict = getUiStrings(lang);
      for (const ek of edgeKinds) {
        const lbl = dict.compassPopupEdgeLabel(ek);
        assert.ok(lbl !== "" && !lbl.includes("_"), `${lang} ${ek} -> ${lbl}`);
      }
      assert.equal(dict.compassPopupEdgeLabel("custom_edge_name").includes("_"), false);
      assert.equal(graphNodeKindLabel(dict, "CanonicalSource").includes("_"), false);
      assert.equal(graphNodeKindLabel(dict, "InterpretiveAngle").includes("_"), false);
    }
  });
});
