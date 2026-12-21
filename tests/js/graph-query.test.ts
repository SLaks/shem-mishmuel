import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { SAMPLE_MAAMAR } from "./fixtures/sampleMaamar.ts";

import {
  buildCitationGenealogyTree,
  buildCompassEgoGraph,
  buildGraphIndexFromMaamarim,
  buildMaamarArgumentBlueprint,
  buildSourceReverseExplorer,
  classifyCitationSciteIntent,
  compileGraphTopology,
  computeIdfStepCost,
  findIdfShortestPaths,
  getMaamarIncomingBacklinks,
} from "../../web/src/lib/graphQuery.ts";
import type { Maamar } from "../../web/src/types/corpus.ts";

describe("IDF-penalized shortest-path bridge & topology compilation", () => {
  it("penalizes high-DF mega-hubs via 1 / log(1 + N / df) and routes top k=3 paths through specific bridges", () => {
    assert.ok(computeIdfStepCost(250, 300) > computeIdfStepCost(2, 300) * 5);

    // Compact integer/tuple topology with 1 mega-hub (Genesis 1:1, df=260) and 3 specific bridges (df=2..5)
    const topology = compileGraphTopology({
      total_maamarim: 300,
      node_kinds: ["Maamar", "CanonicalSource", "Work", "Topic"],
      edge_kinds: ["reinterprets_or_supports", "extracts_verbal_diyuk", "parallel_iyun", "shares_topic"],
      nodes: [
        { idx: 0, node_id: "vayeshev-5671-01", kind: 0, label_he: "וישב תרע״א", year: 5671, df: 1 },
        { idx: 1, node_id: "chanukah-5678-02", kind: 0, label_he: "חנוכה תרע״ח", year: 5678, df: 1 },
        { idx: 2, node_id: "src:Genesis 1:1", kind: 1, label_he: "בראשית א׳:א׳ (Mega-Hub)", df: 260, tier: 1 },
        { idx: 3, node_id: "src:Shabbat 21b:4", kind: 1, label_he: "שבת כ״א ע״ב", df: 3, tier: 2 },
        { idx: 4, node_id: "work:Avnei Nezer OC 508", kind: 2, label_he: "אבני נזר או״ח ת״קח", df: 2, tier: 6 },
        { idx: 5, node_id: "src:Zohar 2:14a", kind: 1, label_he: "זוהר ב׳ י״ד ע״א", df: 5, tier: 3 },
      ],
      edges: [
        // Direct 1-hop link exists, but minHops=2 looks for 2..4-hop conceptual bridges
        [0, 1, 2],
        // Mega-hub bridge
        [0, 2, 0],
        [1, 2, 0],
        // Specific bridge 1 (df=2, Avnei Nezer)
        [0, 4, 2],
        [1, 4, 2],
        // Specific bridge 2 (df=3, Shabbat 21b)
        [0, 3, 1],
        [1, 3, 1],
        // Specific bridge 3 (df=5, Zohar)
        [0, 5, 1],
        [1, 5, 1],
      ],
    });

    const paths = findIdfShortestPaths(topology, "vayeshev-5671-01", "chanukah-5678-02", {
      k: 3,
      minHops: 2,
      maxHops: 4,
    });

    assert.equal(paths.length, 3);
    const bridgeNodeIds = paths.map((p) => p.nodes[1]?.id);
    // Ordered strictly from lowest DF (highest IDF) to higher DF, completely avoiding Mega-Hub Genesis 1:1!
    assert.deepEqual(bridgeNodeIds, [
      "work:Avnei Nezer OC 508",
      "src:Shabbat 21b:4",
      "src:Zohar 2:14a",
    ]);
    for (const p of paths) {
      assert.ok(p.hopCount >= 2 && p.hopCount <= 4);
      assert.equal(new Set(p.nodes.map((n) => n.idx)).size, p.nodes.length, "paths must be loopless");
    }
  });
});

describe("4-Quadrant Compass Ego-Graph & Scite Source Reverse-Explorer", () => {
  const mEarlier: Maamar = {
    maamar_id: "vayeshev-5670-01",
    volume_id: "bereishis",
    section_id: "vayeshev",
    sequence_in_year: 1,
    year: { hebrew: 'תר"ע', numeric: 5670 },
    occasion: { label_he: 'שנת תר"ע' },
    title: { header_he: "מאמר מוקדם תר״ע", dibur_hamatchil_he: "להבין" },
    segments: [{ seg_index: 1, source_raw: "תוכן מוקדם" }],
    citations: [
      {
        citation_id: "cit-e1",
        seg_index: 1,
        category: "bavli",
        citation_mode: "direct_quote",
        usage_role: "kushya_target",
        sefaria_ref: "Shabbat 21b:2",
        display_ref_he: "שבת כ״א ע״ב",
        angle_id: "ang-ner",
        angle_label_he: "קושית נר חנוכה",
        verification: { status: "verified_exact", confidence: 0.95 },
      },
    ],
  };

  const mCenter: Maamar = {
    maamar_id: "vayeshev-5674-01",
    volume_id: "bereishis",
    section_id: "vayeshev",
    sequence_in_year: 1,
    year: { hebrew: 'תרע"ד', numeric: 5674 },
    occasion: { label_he: 'שנת תרע"ד' },
    title: { header_he: "מאמר מרכזי תרע״ד", dibur_hamatchil_he: "להבין" },
    mavo: {
      summary_he: "סיכום",
      core_yesod: {
        statement_he: "יסוד",
        halacha_to_chassidus_bridge: {
          halachic_topic_he: "כבתה אין זקוק לה",
          source_ref_he: "שבת כ״א ע״ב",
          conceptual_translation_he: "הארה פנימית",
        },
      },
    },
    segments: [{ seg_index: 1, source_raw: "תוכן מרכזי" }],
    citations: [
      {
        citation_id: "cit-c1",
        seg_index: 1,
        category: "bavli",
        citation_mode: "direct_quote",
        usage_role: "diyuk_wording",
        sefaria_ref: "Shabbat 21b:2",
        display_ref_he: "שבת כ״א ע״ב",
        diyuk_check: { has_verbal_diyuk: true, diyuk_phrase_in_sefaria: true },
        angle_id: "ang-ner",
        angle_label_he: "קושית נר חנוכה",
      },
    ],
    parallels: [
      {
        parallel_id: "par-an",
        tier: "iyun",
        seg_index: 1,
        target_work: { sefer_he: "אבני נזר", intellectual_stream: "sochatchov_avnei_nezer" },
        display_ref_he: "אבני נזר או״ח ת״ע",
      },
    ],
    self_refs: [
      {
        self_ref_id: "sr-1",
        seg_index: 1,
        target_maamar_id: "vayeshev-5670-01",
        display_ref_he: "וישב תר״ע",
      },
    ],
    theme_memberships: [{ theme_id: "shabbos-unity" }],
  };

  const mLater: Maamar = {
    maamar_id: "vayeshev-5680-01",
    volume_id: "bereishis",
    section_id: "vayeshev",
    sequence_in_year: 1,
    year: { hebrew: 'תר"פ', numeric: 5680 },
    occasion: { label_he: 'שנת תר"פ' },
    title: { header_he: "מאמר מאוחר תר״פ", dibur_hamatchil_he: "להבין" },
    segments: [{ seg_index: 1, source_raw: "תוכן מאוחר" }],
    self_refs: [
      {
        self_ref_id: "sr-backlink",
        seg_index: 1,
        target_maamar_id: "vayeshev-5674-01",
        display_ref_he: "וישב תרע״ד",
      },
    ],
  };

  it("places classical roots top, predecessors/earlier years right, later years left, and concepts/halacha bottom", () => {
    const idx = buildGraphIndexFromMaamarim([mEarlier, mCenter, mLater]);
    const compass = buildCompassEgoGraph(idx, "vayeshev-5674-01", { maamar: mCenter });

    assert.ok(compass.top.some((n) => n.sefariaRef === "Shabbat 21b:2"));
    assert.ok(compass.right.some((n) => n.nodeId === "vayeshev-5670-01"));
    assert.ok(compass.right.some((n) => n.nodeId === "work:אבני נזר"));
    assert.ok(compass.left.some((n) => n.nodeId === "vayeshev-5680-01"));
    assert.ok(compass.bottom.some((n) => n.nodeKind === "HalachaBridge"));
    assert.ok(compass.bottom.some((n) => n.nodeKind === "Topic"));

    const backlinks = getMaamarIncomingBacklinks(idx, "vayeshev-5674-01");
    assert.equal(backlinks.length, 1);
    assert.equal(backlinks[0]?.sourceMaamarId, "vayeshev-5680-01");
  });

  it("aggregates Scite citation-intent tallies and chronologically sorted angle clusters", () => {
    assert.equal(
      classifyCitationSciteIntent({
        citation_mode: "implicit_allusion",
        usage_role: "proof_text",
      }),
      "echoes_without_naming",
    );
    assert.equal(
      classifyCitationSciteIntent({
        citation_mode: "direct_quote",
        usage_role: "proof_text",
        verification: { status: "verified_exact", confidence: 0.96 },
      }),
      "quotes_verbatim_corroboration",
    );

    const idx = buildGraphIndexFromMaamarim([mLater, mCenter, mEarlier]);
    const explorer = buildSourceReverseExplorer("Shabbat 21b:2", {
      index: idx,
      maamarim: [mCenter, mEarlier],
    });

    assert.equal(explorer.totalAppearances, 2);
    assert.equal(explorer.intentTallies.targets_with_kushya, 1);
    assert.equal(explorer.intentTallies.extracts_verbal_diyuk, 1);
    assert.equal(explorer.angleClusters.length, 1);
    const firstCluster = explorer.angleClusters[0];
    assert.ok(firstCluster);
    assert.equal(firstCluster.angleId, "ang-ner");
    // Chronologically sorted 5670 -> 5674
    assert.deepEqual(
      firstCluster.appearances.map((a) => a.year),
      [5670, 5674],
    );
  });
});

describe("Multi-Hop Citation Genealogy Tree & Intra-Maamar Argument Blueprint DAG", () => {
  it("renders dotted ghost intermediaries for cited_via, quoted_in_witnesses, and unresolved_source_id across Tiers 1..7", () => {
    const maamar: Maamar = {
      maamar_id: "test-genealogy",
      volume_id: "bereishis",
      section_id: "vayeshev",
      sequence_in_year: 1,
      year: { hebrew: 'תרע"ב', numeric: 5672 },
      occasion: { label_he: 'שנת תרע"ב' },
      title: { header_he: "מאמר בדיקת שלשלת מקורות", dibur_hamatchil_he: "להבין" },
      segments: [{ seg_index: 1, source_raw: "טקסט" }],
      citations: [
        {
          citation_id: "cit-ghost-witness",
          seg_index: 1,
          category: "zohar_kabbalah",
          sefaria_ref: "Lost Kabbalah Text 1:1",
          display_ref_he: "ספר קבלה קדמון",
          source_text_available: false,
          unresolved_source_id: "unres-kab-1",
          quoted_in_witnesses: [
            {
              sefaria_ref: "Avnei Nezer, Orach Chaim 500:1",
              display_he: "אבני נזר או״ח ת״ק",
              relationship_note_he: "מובא בלשונו באבני נזר",
              source_text_available: true,
            },
          ],
        },
        {
          citation_id: "cit-via-ghost",
          seg_index: 1,
          category: "tanach",
          sefaria_ref: "Genesis 37:1",
          display_ref_he: "בראשית ל״ז:א׳",
          canonical_excerpt_he: "וישב יעקב",
          cited_via: [
            {
              sefaria_ref: "Midrash Lost 4",
              display_he: "מדרש עלום",
              source_text_available: false,
            },
          ],
        },
      ],
    };

    const tree = buildCitationGenealogyTree(maamar);
    const ghostNodes = tree.nodes.filter((n) => n.isGhost);
    assert.equal(ghostNodes.length, 2);
    assert.ok(ghostNodes.some((g) => g.ghostReason === "unresolved_source"));
    assert.ok(ghostNodes.some((g) => g.ghostReason === "cited_via_unavailable"));

    // Dotted edges connect ghost nodes while solid edge connects available witness -> Shem MiShmuel
    assert.ok(tree.edges.some((e) => e.style === "dotted"));
    const witnessToSm = tree.edges.find(
      (e) => e.fromId === "witness:Avnei Nezer, Orach Chaim 500:1" && e.toId === "sm:test-genealogy",
    );
    assert.ok(witnessToSm);
    assert.equal(witnessToSm.style, "solid");

    // Tiers are strictly ascending
    const tierNums = tree.tiers.map((t) => t.tier);
    assert.deepEqual(tierNums, [...tierNums].sort((a, b) => a - b));
  });

  it("builds Intra-Maamar Argument Blueprint DAG with Kushya -> Tirutz tethers and Kinyan veil flags", () => {
    const bpFixture = buildMaamarArgumentBlueprint(SAMPLE_MAAMAR);
    assert.ok(bpFixture.nodes.length >= 2);
    assert.equal(bpFixture.kushyaTethers.length, 2);
    const fixtureNodeIds = new Set(bpFixture.nodes.map((n) => n.id));
    for (const edge of bpFixture.edges) {
      assert.ok(fixtureNodeIds.has(edge.fromNodeId));
      assert.ok(fixtureNodeIds.has(edge.toNodeId));
    }

    // Multi-segment cross-tether test (`k1` raised in seg 2, resolved in seg 4)
    const multiSegMaamar: Maamar = {
      maamar_id: "bp-test",
      volume_id: "bereishis",
      section_id: "vayeshev",
      sequence_in_year: 1,
      year: { hebrew: 'תרע"א', numeric: 5671 },
      occasion: { label_he: 'שנת תרע"א' },
      title: { header_he: "בדיקת מבנה שקלא וטריא", dibur_hamatchil_he: "להבין" },
      mavo: {
        summary_he: "סיכום",
        kushyos: [
          {
            kushya_id: "k1",
            label_he: "קושיא א׳",
            question_he: "מדוע?",
            raised_in_seg: 2,
            resolved_in_segs: [4],
          },
        ],
      },
      segments: [
        { seg_index: 1, discourse_role: "year_header", source_raw: 'שנת תרע"א.' },
        { seg_index: 2, discourse_role: "kushya", source_raw: "ולכאורה קשה טובא", step_he: "הקושיא" },
        { seg_index: 3, discourse_role: "yesod", source_raw: "אכן היסוד הוא", step_he: "היסוד" },
        { seg_index: 4, discourse_role: "tirutz", source_raw: "ובזה מיושב היטב", step_he: "התירוץ", resolves_kushya_ids: ["k1"] },
        { seg_index: 5, discourse_role: "avodah_application", source_raw: "והנה בעבודת האדם", step_he: "העבודה" },
      ],
    };

    const bp = buildMaamarArgumentBlueprint(multiSegMaamar);
    assert.deepEqual(
      bp.nodes.map((n) => n.stage),
      ["kushya", "yesod", "tirutz", "avodah"],
    );
    assert.deepEqual(
      bp.nodes.map((n) => n.concealInKinyan),
      [false, true, true, false],
    );
    const tetherEdges = bp.edges.filter((e) => e.kind === "kushya_resolution");
    assert.equal(tetherEdges.length, 1);
    const firstTether = tetherEdges[0];
    assert.ok(firstTether);
    assert.equal(firstTether.fromNodeId, "bp-seg-2");
    assert.equal(firstTether.toNodeId, "bp-seg-4");
  });
});
