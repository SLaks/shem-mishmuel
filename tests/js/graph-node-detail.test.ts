import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildGraphNodeDetail,
  findSharedGraphBridgesBetweenMaamarim,
  getPopupGraphContext,
  isTopicPageNodeId,
} from "../../web/src/lib/graphNodeDetail.ts";
import { compileGraphTopology } from "../../web/src/lib/graphQuery.ts";
import type {
  CollectiveMotifsDocument,
  GraphDocument,
  TocEntry,
  TopicsDocument,
} from "../../web/src/types/corpus.ts";
import { computeCitationOverlapPct, normalizeExternalUrl, toSefariaUrl } from "../../web/src/utils/format.ts";
import { SAMPLE_MAAMAR } from "./fixtures/sampleMaamar.ts";

describe("Sefaria URL normalization helpers", () => {
  it("converts Sefaria refs with spaces, colons, commas, apostrophes, and semicolons", () => {
    assert.equal(
      toSefariaUrl("Shabbat 21b:5"),
      "https://www.sefaria.org/Shabbat_21b.5",
    );
    assert.equal(
      toSefariaUrl("Sefat Emet, Numbers, Sh'lach 23:3"),
      "https://www.sefaria.org/Sefat_Emet,_Numbers,_Sh'lach_23.3",
    );
    assert.equal(
      toSefariaUrl("Tanya, Part I; Likkutei Amarim 1:5"),
      "https://www.sefaria.org/Tanya,_Part_I;_Likkutei_Amarim_1.5",
    );
  });

  it("rejects external pseudo-prefixes and generic /texts fallback URLs", () => {
    assert.equal(toSefariaUrl("External:אבני נזר"), "");
    assert.equal(toSefariaUrl("Dicta:מגלה עמוקות חלק א#544"), "");
    assert.equal(toSefariaUrl("Otzaria:אמת ואמונה#118"), "");
    assert.equal(toSefariaUrl("Wikisource:יוסיפון#15"), "");
    assert.equal(normalizeExternalUrl("https://www.sefaria.org/texts"), "");
    assert.equal(normalizeExternalUrl("https://www.sefaria.org/texts/"), "");
    assert.equal(normalizeExternalUrl("https://www.sefaria.org/External%3Afoo"), "");
  });

  it("normalizes explicit Sefaria URLs containing colons or %3A while preserving non-Sefaria URLs", () => {
    assert.equal(
      normalizeExternalUrl("https://sefaria.org/Sefat_Emet,_Genesis,_Vayigash_8:6"),
      "https://www.sefaria.org/Sefat_Emet,_Genesis,_Vayigash_8.6",
    );
    assert.equal(
      normalizeExternalUrl("https://www.sefaria.org/Shabbat%2021b%3A2"),
      "https://www.sefaria.org/Shabbat_21b.2",
    );
    assert.equal(
      normalizeExternalUrl("https://he.wikisource.org/wiki/Test"),
      "https://he.wikisource.org/wiki/Test",
    );
    assert.equal(
      normalizeExternalUrl(
        "https://www.sefaria.org/Sha%27ar_HaKavanot%2C_Sermons_on_Passover_12.4",
      ),
      "https://www.sefaria.org/Sha'ar_HaKavanot,_Sermons_on_Passover_12.4",
    );
  });

  it("caps inflated bag-of-words overlap percentages against localized lexical_fidelity", () => {
    assert.equal(
      computeCitationOverlapPct(
        { verification: { accuracy_scores: { dimensions: { lexical_fidelity: 0.57 } } } },
        { deterministic_checks: { ngram_jaccard_overlap: 1.0 } },
      ),
      57,
    );
    assert.equal(
      computeCitationOverlapPct(
        { verification: { accuracy_scores: { dimensions: { lexical_fidelity: 0.96 } } } },
        { deterministic_checks: { ngram_jaccard_overlap: 0.99 } },
      ),
      99,
    );
    assert.equal(
      computeCitationOverlapPct(
        { verification: { accuracy_scores: { dimensions: { lexical_fidelity: 0.64 } } } },
        { deterministic_checks: { ngram_jaccard_overlap: null } },
      ),
      64,
    );
  });
});

describe("graphNodeDetail builder and compass popup helpers", () => {
  const topology = compileGraphTopology({
    total_maamarim: 3,
    nodes: [
      { idx: 0, id: "maamar:m-a", kind: "Maamar", label_he: "מאמר א׳", year: 5671, df: 1 },
      { idx: 1, id: "maamar:m-b", kind: "Maamar", label_he: "מאמר ב׳", year: 5675, df: 1 },
      { idx: 2, id: "topic:top-1", kind: "Topic", label_he: "אור הגנוז", df: 2 },
      { idx: 3, id: "mashal:msh-1", kind: "Mashal", label_he: "משל הנר", df: 2 },
      {
        idx: 4,
        id: "source:Shabbat 21b:5",
        kind: "CanonicalSource",
        label_he: "שבת כ״א ע״ב",
        sefaria_ref: "Shabbat 21b:5",
        df: 2,
      },
      {
        idx: 5,
        id: "kushya:ksh-1",
        kind: "Kushya",
        label_he: "קושיא בשבת",
        df: 1,
      },
      {
        idx: 6,
        id: "angle:Shabbat 21b:5#ang-1",
        kind: "InterpretiveAngle",
        label_he: "זווית אור חנוכה",
        df: 1,
      },
    ],
    edges: [
      { src: 0, dst: 2, kind: "shares_topic", seg_index: 2 },
      { src: 1, dst: 2, kind: "shares_topic", seg_index: 3 },
      { src: 0, dst: 3, kind: "uses_mashal", seg_index: 4 },
      { src: 1, dst: 3, kind: "uses_mashal", seg_index: 2 },
      { src: 0, dst: 4, kind: "quotes_verbatim_corroboration", seg_index: 2 },
      { src: 1, dst: 4, kind: "resolves_contradiction_with", seg_index: 3 },
      { src: 0, dst: 5, kind: "raises_kushya", seg_index: 1 },
      { src: 5, dst: 4, kind: "kushya_anchors_source" },
      { src: 0, dst: 6, kind: "interprets_via_angle", seg_index: 2 },
      { src: 6, dst: 4, kind: "angle_on_source" },
    ],
  });

  const tocById: Readonly<Record<string, TocEntry>> = {
    "m-a": {
      maamar_id: "m-a",
      section_id: "chanukah",
      section_title_he: "חנוכה",
      header_he: "מאמר א׳ בחנוכה",
      year_he: 'תרע"א',
      year_numeric: 5671,
      sequence_in_year: 1,
      occasion_label_he: "חנוכה",
      dibur_hamatchil_he: "מאמר א׳",
      sefaria_ref: "Shem MiShmuel, Chanukah 1",
      stats: { segment_count: 5, citation_count: 2, parallel_count: 1, word_count: 500, estimated_minutes: 5 },
      shard_path: "data/maamarim/chanukah/m-a.json",
    },
    "m-b": {
      maamar_id: "m-b",
      section_id: "chanukah",
      section_title_he: "חנוכה",
      header_he: "מאמר ב׳ בחנוכה",
      year_he: 'תרע"ה',
      year_numeric: 5675,
      sequence_in_year: 1,
      occasion_label_he: "חנוכה",
      dibur_hamatchil_he: "מאמר ב׳",
      sefaria_ref: "Shem MiShmuel, Chanukah 2",
      stats: { segment_count: 5, citation_count: 2, parallel_count: 1, word_count: 500, estimated_minutes: 5 },
      shard_path: "data/maamarim/chanukah/m-b.json",
    },
  };

  const topicsDoc: TopicsDocument = {
    schema_version: "1.0.0",
    facets: [{ facet_id: "avodah", label_he: "עבודת ה׳" }],
    topics: [
      {
        topic_id: "top-1",
        facet_id: "avodah",
        term_he: "אור הגנוז",
        glossary_definition_he: "האור שנברא ביום הראשון ונגנז לצדיקים.",
        aliases_he: ["האור הראשון"],
        related_topic_ids: [],
        occurrences: [
          { maamar_id: "m-a", seg_indices: [2], angle_summary_he: "והנה אור הגנוז..." },
        ],
      },
    ],
  };

  const graphDoc: GraphDocument = {
    schema_version: "1.0.0",
    kushya_matrix: [],
    mashal_index: [
      {
        mashal_id: "msh-1",
        motif_key: "candle",
        title_he: "משל הנר והאבוקה",
        keywords_he: ["נר", "שמן"],
        occurrences: [
          {
            maamar_id: "m-a",
            title_he: "מאמר א׳",
            year_he: 'תרע"א',
            seg_index: 4,
            excerpt_he: "משל לנר המאיר...",
          },
        ],
      },
    ],
    lineage_triads: [],
    rare_pair_bridges: [],
    halacha_bridge_graph: [],
    citation_expounder_graph: [
      {
        base_ref: "Shabbat 21b:5",
        display_he: "שבת כ״א ע״ב",
        angles: [
          {
            angle_id: "ang-1",
            angle_label_he: "זווית אור חנוכה",
            sm_occurrences: [{ maamar_id: "m-a", seg_index: 2, title_he: "מאמר א׳" }],
            external_expounders: [],
          },
        ],
      },
    ],
  };

  const motifsDoc: CollectiveMotifsDocument = {
    schema_version: "1.0.0",
    motifs: [],
  };

  it("classifies bottom-quadrant topic page node IDs", () => {
    assert.equal(isTopicPageNodeId("topic:top-1"), true);
    assert.equal(isTopicPageNodeId("kushya:ksh-1"), true);
    assert.equal(isTopicPageNodeId("mashal:msh-1"), true);
    assert.equal(isTopicPageNodeId("halacha:chanukah-5671-01"), true);
    assert.equal(isTopicPageNodeId("motif:mtf-1"), true);
    assert.equal(isTopicPageNodeId("angle:Shabbat 21b:5#ang-1"), true);
    assert.equal(isTopicPageNodeId("source:Shabbat 21b:5"), false);
    assert.equal(isTopicPageNodeId("maamar:m-a"), false);
  });

  it("builds a rich Topic detail model with graph-based related nodes and sources", () => {
    const detail = buildGraphNodeDetail({
      nodeId: "topic:top-1",
      index: topology,
      topicsDoc,
      graphDoc,
      collectiveMotifsDoc: motifsDoc,
      tocById,
    });
    assert.equal(detail.found, true);
    assert.equal(detail.titleHe, "אור הגנוז");
    assert.equal(detail.facetLabelHe, "עבודת ה׳");
    assert.deepEqual(detail.aliasesHe, ["האור הראשון"]);
    assert.equal(detail.discourses.length, 2);
    assert.ok(detail.relatedNodes.some((r) => r.nodeId === "mashal:msh-1"));
    assert.ok(
      detail.connectedSources.some(
        (s) => s.externalUrl === "https://www.sefaria.org/Shabbat_21b.5",
      ),
    );
  });

  it("synthesizes HalachaBridge detail from origin maamar mavo bridge", () => {
    const detail = buildGraphNodeDetail({
      nodeId: `halacha:${SAMPLE_MAAMAR.maamar_id}`,
      index: topology,
      topicsDoc,
      graphDoc,
      collectiveMotifsDoc: motifsDoc,
      tocById,
      originMaamar: SAMPLE_MAAMAR,
    });
    assert.equal(detail.kind, "HalachaBridge");
    assert.equal(detail.isHalachaSynthesis, true);
    assert.equal(detail.browseSubtab, "bridges");
  });

  it("resolves InterpretiveAngle node IDs with parent Sefaria URL", () => {
    const detail = buildGraphNodeDetail({
      nodeId: "angle:Shabbat 21b:5#ang-1",
      index: topology,
      topicsDoc,
      graphDoc,
      collectiveMotifsDoc: motifsDoc,
      tocById,
    });
    assert.equal(detail.found, true);
    assert.equal(detail.titleHe, "זווית אור חנוכה");
    assert.equal(detail.parentSource?.externalUrl, "https://www.sefaria.org/Shabbat_21b.5");
  });

  it("finds shared graph bridges between two discourses and popup context for sources", () => {
    const bridges = findSharedGraphBridgesBetweenMaamarim(topology, "m-a", "m-b");
    assert.ok(bridges.some((b) => b.nodeId === "topic:top-1"));
    assert.ok(bridges.some((b) => b.nodeId === "mashal:msh-1"));
    assert.ok(
      bridges.some(
        (b) =>
          b.nodeId === "source:Shabbat 21b:5" &&
          b.externalUrl === "https://www.sefaria.org/Shabbat_21b.5",
      ),
    );

    const ctx = getPopupGraphContext(topology, "source:Shabbat 21b:5", "m-a", tocById);
    assert.equal(ctx.connectedDiscourses.length, 1);
    assert.equal(ctx.connectedDiscourses[0]?.maamarId, "m-b");
  });
});
