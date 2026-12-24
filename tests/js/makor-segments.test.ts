import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildAnnotatedMakorNodes,
  buildRawToPointedMap,
  type MakorNode,
  type NumberedCitation,
} from "../../web/src/reader/makorSegments.ts";
import type { Segment } from "../../web/src/types/corpus.ts";
import { SAMPLE_MAAMAR } from "./fixtures/sampleMaamar.ts";

function flattenVisibleText(nodes: readonly MakorNode[]): string {
  let out = "";
  for (const n of nodes) {
    switch (n.kind) {
      case "text":
        out += n.text;
        break;
      case "cit-sup":
      case "cit-sup-group":
        break;
      case "typo":
      case "rt":
      case "gloss":
      case "cit-phrase":
      case "self-ref":
      case "pivot":
        out += flattenVisibleText(n.children);
        break;
    }
  }
  return out;
}

function collectKinds(nodes: readonly MakorNode[], out: string[] = []): string[] {
  for (const n of nodes) {
    out.push(n.kind);
    if ("children" in n) {
      collectKinds(n.children, out);
    }
  }
  return out;
}

test("buildRawToPointedMap maps raw consonant offsets to vocalized offsets and preserves maqaf", () => {
  const raw = "אמר־לו ה'";
  const pointed = "אָמַר־לוֹ ה׳";
  const map = buildRawToPointedMap(raw, pointed);
  assert.equal(map[0], 0);
  // "אמר" (3 raw chars) -> "אָמַר" (5 pointed chars: א, kamatz, מ, patach, ר)
  assert.equal(map[3], 5);
  // maqaf at raw[3] maps to pointed[5] and advances by 1
  assert.equal(map[4], 6);
  assert.equal(map[raw.length], pointed.length);
});

test("buildAnnotatedMakorNodes composes overlapping citation, gloss, rt, and typo layers cleanly", () => {
  const segment: Segment = {
    seg_index: 2,
    source_raw: 'וישב יעקב בארץ מגורי אביו ע"פ המדרש לקולין',
    source_nikud: 'וַיֵּשֶׁב יַעֲקֹב בְּאֶרֶץ מְגוּרֵי אָבִיו ע"פ הַמִּדְרָשׁ לְקוּלִין',
    rashei_tevos: [{ char_start: 26, char_end: 29, abbr: 'ע"פ', expanded_he: "על פי" }],
    glosses_he: [{ char_start: 26, char_end: 36, phrase_he: 'ע"פ המדרש', gloss_he: "על פי דרשת חז״ל" }],
    typos: [
      {
        char_start: 37,
        char_end: 43,
        original_he: "לקולין",
        suggested_he: "למקולין",
        suggested_nikud: "לְמַקּוּלִין",
        note_he: "חסר מ״ם",
      },
    ],
    editorial: {
      punct_edits: [
        { raw_pos: 25, replace_len: 0, text: "," },
        { raw_pos: 0, replace_len: 0, text: "”" },
      ],
    },
  };
  const citations: readonly NumberedCitation[] = [
    {
      citation_id: "cit-1",
      seg_index: 2,
      _num: 1,
      display_ref_he: "בראשית ל״ז:א׳",
      sefaria_ref: "Genesis 37:1",
      source_anchor: { char_start: 0, char_end: 25, exact_text: "וישב יעקב בארץ מגורי אביו" },
    },
    {
      citation_id: "cit-2",
      seg_index: 2,
      _num: 2,
      display_ref_he: "בראשית רבה",
      sefaria_ref: "Bereishit Rabbah",
      source_anchor: { char_start: 5, char_end: 25, exact_text: "יעקב בארץ מגורי אביו" },
    },
  ];

  const nodes = buildAnnotatedMakorNodes({
    segment,
    citations,
    showNikud: true,
    showPunct: true,
  });

  // Keys are strictly unique across siblings
  const keys = nodes.map((n) => n.key);
  assert.equal(new Set(keys).size, keys.length);

  // Two citations ending at index 25 collapse into a cit-sup-group
  const supGroup = nodes.find((n) => n.kind === "cit-sup-group");
  assert.ok(supGroup);
  assert.equal(supGroup.items.length, 2);
  assert.equal(supGroup.items[0]?.num, 1);
  assert.equal(supGroup.items[1]?.num, 2);

  // Overlapping gloss + rt contains both layers
  const kinds = collectKinds(nodes);
  assert.ok(kinds.includes("cit-phrase"));
  assert.ok(kinds.includes("gloss"));
  assert.ok(kinds.includes("rt"));
  assert.ok(kinds.includes("typo"));

  // Visible text preserves the pointed passage plus inserted punctuation
  const visible = flattenVisibleText(nodes);
  assert.ok(visible.startsWith("”וַיֵּשֶׁב"));
  assert.ok(visible.includes("אָבִיו,"));
  assert.ok(visible.includes("לְקוּלִין"));

  // Stable across identical calls (deterministic keys)
  const nodesAgain = buildAnnotatedMakorNodes({
    segment,
    citations,
    showNikud: true,
    showPunct: true,
  });
  assert.deepEqual(nodes, nodesAgain);
});

test("buildAnnotatedMakorNodes suppresses punct edits when showPunct is false on annotated fixture segment", () => {
  const maamar = SAMPLE_MAAMAR;
  const seg = maamar.segments[1];
  assert.ok(seg);
  const cits: NumberedCitation[] = (maamar.citations ?? [])
    .filter((c) => c.seg_index === seg.seg_index)
    .map((c, idx) => ({ ...c, _num: idx + 1 }));

  const nodes = buildAnnotatedMakorNodes({
    segment: seg,
    citations: cits,
    selfRefs: (maamar.self_refs ?? []).filter((sr) => sr.seg_index === seg.seg_index),
    showNikud: false,
    showPunct: false,
  });

  // Without punct_edits or nikud, flattened visible text equals source_raw verbatim
  assert.equal(flattenVisibleText(nodes), seg.source_raw);

  // With nikud and punct enabled, all fixture layers compose cleanly at exact boundaries
  const pointedNodes = buildAnnotatedMakorNodes({
    segment: seg,
    citations: cits,
    selfRefs: (maamar.self_refs ?? []).filter((sr) => sr.seg_index === seg.seg_index),
    showNikud: true,
    showPunct: true,
  });
  const pointedKinds = collectKinds(pointedNodes);
  assert.ok(pointedKinds.includes("cit-phrase"));
  assert.ok(pointedKinds.includes("rt"));
  assert.ok(pointedKinds.includes("gloss"));
  const pointedVisible = flattenVisibleText(pointedNodes);
  assert.ok(pointedVisible.includes("”וַיְכֻלּוּ הַשָּׁמַיִם וְגו'“"));
});

test("buildAnnotatedMakorNodes classifies opening vs closing quote glyphs by glyph identity", () => {
  // Opening quote immediately after a citation end + letter boundary must stay after the
  // prior citation's superscript (afterSupInsertsMap), while closing quote precedes the superscript.
  const segment: Segment = {
    seg_index: 1,
    source_raw: "אמר רב פלוני שהצדיקים יושבים",
    source_nikud: "אָמַר רַב פְּלוֹנִי שֶׁהַצַּדִּיקִים יוֹשְׁבִים",
    editorial: {
      punct_edits: [
        { raw_pos: 13, replace_len: 0, text: "”" },
        { raw_pos: 28, replace_len: 0, text: "“" },
      ],
    },
  };
  const citations: readonly NumberedCitation[] = [
    {
      citation_id: "cit-prev",
      seg_index: 1,
      _num: 1,
      display_ref_he: "מקור א׳",
      sefaria_ref: "Gen 1:1",
      source_anchor: { char_start: 0, char_end: 13, exact_text: "אמר רב פלוני " },
    },
    {
      citation_id: "cit-quote",
      seg_index: 1,
      _num: 2,
      display_ref_he: "ברכות י״ז ע״א",
      sefaria_ref: "Berakhot 17a:12",
      source_anchor: { char_start: 13, char_end: 28, exact_text: "שהצדיקים יושבים" },
    },
  ];
  const nodes = buildAnnotatedMakorNodes({ segment, citations, showNikud: false, showPunct: true });
  const visibleOrder = nodes.map((n) => (n.kind === "cit-sup" ? `[${String(n.num)}]` : flattenVisibleText([n]))).join("");
  // Opening ” at 13 must appear AFTER [1], while closing “ at 28 must appear BEFORE [2]
  assert.equal(visibleOrder, "אמר רב פלוני [1]”שהצדיקים יושבים“[2]");
});

test("buildAnnotatedMakorNodes enforces half-open sub-segment ownership [rStart, rEnd) without duplicating quotes", () => {
  const segment: Segment = {
    seg_index: 1,
    source_raw: "פסוק ראשון. פסוק שני.",
    source_nikud: "פָּסוּק רִאשׁוֹן. פָּסוּק שֵׁנִי.",
    editorial: {
      punct_edits: [
        { raw_pos: 0, replace_len: 0, text: "”" },
        { raw_pos: 10, replace_len: 0, text: "“" },
        { raw_pos: 12, replace_len: 0, text: "”" },
        { raw_pos: 20, replace_len: 0, text: "“" },
      ],
      sub_segments: [
        { sub_index: 1, raw_start: 0, raw_end: 12 },
        { sub_index: 2, raw_start: 12, raw_end: 21 },
      ],
    },
  };
  const sub1 = buildAnnotatedMakorNodes({
    segment,
    citations: [],
    showNikud: false,
    showPunct: true,
    rangeStart: 0,
    rangeEnd: 12,
  });
  const sub2 = buildAnnotatedMakorNodes({
    segment,
    citations: [],
    showNikud: false,
    showPunct: true,
    rangeStart: 12,
    rangeEnd: 21,
  });
  const txt1 = flattenVisibleText(sub1);
  const txt2 = flattenVisibleText(sub2);
  // Opening quote at boundary 12 belongs strictly to sub-segment 2, never trailing at the end of sub-segment 1
  assert.equal(txt1, "”פסוק ראשון“. ");
  assert.equal(txt2, "”פסוק שני“.");

  // And if a closing quote sits right at the split boundary 12, it belongs strictly to sub-segment 1
  const boundaryCloseSeg: Segment = {
    seg_index: 1,
    source_raw: "ציטוט ראשון המשך שני",
    editorial: {
      punct_edits: [
        { raw_pos: 0, replace_len: 0, text: "”" },
        { raw_pos: 11, replace_len: 0, text: "“" },
      ],
    },
  };
  const b1 = flattenVisibleText(
    buildAnnotatedMakorNodes({
      segment: boundaryCloseSeg,
      citations: [],
      showNikud: false,
      showPunct: true,
      rangeStart: 0,
      rangeEnd: 11,
    }),
  );
  const b2 = flattenVisibleText(
    buildAnnotatedMakorNodes({
      segment: boundaryCloseSeg,
      citations: [],
      showNikud: false,
      showPunct: true,
      rangeStart: 11,
      rangeEnd: 20,
    }),
  );
  assert.equal(b1, "”ציטוט ראשון“");
  assert.equal(b2, " המשך שני");
});

test("buildAnnotatedMakorNodes omits inline cit-phrase underline on apparatus_tier=remez while keeping footnote sup", () => {
  const segment: Segment = {
    seg_index: 2,
    source_raw: "והנה ענין נר חנוכה הוא אור העליון המאיר בחשכת הגלות.",
  };
  const citations: readonly NumberedCitation[] = [
    {
      citation_id: "cit-remez-1",
      _num: 1,
      seg_index: 2,
      citation_mode: "paraphrase",
      apparatus_tier: "remez",
      sefaria_ref: "Shabbat 21b:3",
      display_ref_he: "שבת כ״א ע״ב",
      source_anchor: {
        char_start: 5,
        char_end: 26,
        exact_text: "ענין נר חנוכה הוא אור",
      },
    },
  ];
  const nodes = buildAnnotatedMakorNodes({
    segment,
    citations,
    showNikud: false,
    showPunct: true,
  });
  assert.equal(
    nodes.some((n) => n.kind === "cit-phrase"),
    false,
    "Remez citation must not render an inline cit-phrase highlight underline",
  );
  const supNode = nodes.find((n) => n.kind === "cit-sup");
  assert.ok(supNode);
  assert.equal(supNode.isImplicitAllusion, true);
});
