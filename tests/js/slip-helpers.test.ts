import assert from "node:assert/strict";
import { test } from "node:test";
import {
  clampSlipSize,
  computeSlipScrollDelta,
  createSlipPulseDispatcher,
  extractPointedAnchorText,
  extractRelevantSnippet,
  resolveSlipCardHeightStyle,
  shouldPulseOpenSlip,
} from "../../web/src/reader/slipHelpers.ts";
import type { Maamar } from "../../web/src/types/corpus.ts";

function makeSampleMaamar(): Maamar {
  const prefix =
    "פתיחה ארוכה מאוד המסבירה את הרקע הכללי של המאמר בענין הפרשה והזמן והמקום שבו נאמרו הדברים הקדושים ";
  const match = "וישב יעקב בארץ מגורי אביו";
  const suffix =
    " והנה יש להבין מאי דכתיב בפרשה זו ולמה נקט הלשון הזה דוקא להורות על מדרגתו הגבוהה של יעקב אבינו ע״ה";
  const raw = `${prefix}${match}${suffix}`;
  const aStart = prefix.length;
  const aEnd = aStart + match.length;

  return {
    maamar_id: "sample-5671-01",
    volume_id: "bereishit",
    section_id: "vayeshev",
    sequence_in_year: 1,
    year: { hebrew: 'תרע"א', numeric: 5671 },
    occasion: { label_he: "פרשת וישב" },
    title: { header_he: "מאמר לדוגמה", dibur_hamatchil_he: "וישב יעקב" },
    mavo: { summary_he: "סיכום קצר של המאמר לדוגמה בענין ישיבת יעקב." },
    segments: [
      {
        seg_index: 2,
        source_raw: raw,
        step_he: "ביאור פסוק וישב יעקב",
      },
      {
        seg_index: 3,
        source_raw: "אמר־לו ה' לך לך",
        source_nikud: "אָמַר־לוֹ ה׳ לֶךְ לְךָ",
        step_he: "הציווי לאברהם",
      },
    ],
    citations: [
      {
        citation_id: "cit-a",
        seg_index: 2,
        display_ref_he: "בראשית ל״ז:א׳",
        sefaria_ref: "Genesis 37:1",
        source_anchor: { char_start: aStart, char_end: aEnd, exact_text: match },
      },
      {
        citation_id: "cit-b",
        seg_index: 3,
        display_ref_he: "בראשית י״ב:א׳",
        sefaria_ref: "Genesis 12:1",
        source_anchor: { char_start: 10, char_end: 15, exact_text: "לך לך" },
      },
    ],
    parallels: [
      {
        parallel_id: "par-1",
        seg_index: 2,
        display_ref_he: "שפת אמת",
        target_work: { sefer_he: "שפת אמת" },
        dibur_hamatchil_he: "והנה יש להבין",
      },
    ],
  };
}

test("extractRelevantSnippet centers on exact citation anchor with word-boundary ellipses", () => {
  const maamar = makeSampleMaamar();
  const res = extractRelevantSnippet(maamar, {
    segIndex: 2,
    refId: "cit-a",
    showNikud: false,
    windowRadius: 35,
  });
  assert.ok(res !== null);
  assert.equal(res.match, "וישב יעקב בארץ מגורי אביו");
  assert.equal(res.hasEllipsisStart, true);
  assert.equal(res.hasEllipsisEnd, true);
  assert.equal(res.stepHe, "ביאור פסוק וישב יעקב");
  assert.ok(!res.before.startsWith(" "), "before window should snap cleanly to word start");
  assert.ok(res.after.length > 0 && res.after.length <= 45);
});

test("extractRelevantSnippet maps raw offsets through source_nikud preserving maqaf", () => {
  const maamar = makeSampleMaamar();
  const pointed = extractRelevantSnippet(maamar, {
    segIndex: 3,
    refId: "cit-b",
    showNikud: true,
  });
  assert.ok(pointed !== null);
  assert.equal(pointed.before, "אָמַר־לוֹ ה׳ ");
  assert.equal(pointed.match, "לֶךְ לְךָ");
  assert.equal(pointed.hasEllipsisStart, false);
  assert.equal(pointed.hasEllipsisEnd, false);

  const unpointed = extractRelevantSnippet(maamar, {
    segIndex: 3,
    refId: "cit-b",
    showNikud: false,
  });
  assert.ok(unpointed !== null);
  assert.equal(unpointed.before, "אמר־לו ה' ");
  assert.equal(unpointed.match, "לך לך");
});

test("extractRelevantSnippet falls back to sefariaRef, parallel DH, anchor text, and mavo summary", () => {
  const maamar = makeSampleMaamar();

  const byRef = extractRelevantSnippet(maamar, {
    segIndex: 2,
    sefariaRef: "Genesis 37:1",
    showNikud: false,
  });
  assert.ok(byRef !== null);
  assert.equal(byRef.match, "וישב יעקב בארץ מגורי אביו");

  const byPar = extractRelevantSnippet(maamar, {
    segIndex: 2,
    refId: "par-1",
    showNikud: false,
  });
  assert.ok(byPar !== null);
  assert.equal(byPar.match, "והנה יש להבין");

  const byFallbackText = extractRelevantSnippet(maamar, {
    segIndex: 2,
    fallbackAnchorText: "מדרגתו הגבוהה",
    showNikud: false,
  });
  assert.ok(byFallbackText !== null);
  assert.equal(byFallbackText.match, "מדרגתו הגבוהה");

  const missingSeg = extractRelevantSnippet(maamar, {
    segIndex: 99,
    showNikud: false,
  });
  assert.ok(missingSeg !== null);
  assert.equal(missingSeg.match, "");
  assert.equal(missingSeg.before, "סיכום קצר של המאמר לדוגמה בענין ישיבת יעקב.");
});

test("computeSlipScrollDelta scrolls popup and full source span into view without clipping top", () => {
  // Popup already fits above bottom margin -> no scroll
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 220,
      slipBottom: 600,
      spanTop: 180,
      topBarBottom: 48,
      viewportHeight: 800,
    }),
    0,
  );

  // Popup extends 120px below safeBottom (784) and span has plenty of room above -> scroll exact 120px
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 400,
      slipBottom: 904,
      spanTop: 320,
      topBarBottom: 48,
      viewportHeight: 800,
    }),
    120,
  );

  // Combined height exceeds viewport -> cap scroll so spanTop stays at safeTop (60)
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 260,
      slipBottom: 960,
      spanTop: 150,
      topBarBottom: 48,
      viewportHeight: 800,
    }),
    90,
  );

  // Highlighted source span already touches top bar safeTop -> do not scroll further up
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 200,
      slipBottom: 950,
      spanTop: 55,
      topBarBottom: 48,
      viewportHeight: 800,
    }),
    0,
  );

  // Sub-pixel / 1px jitter threshold -> return 0
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 200,
      slipBottom: 785,
      spanTop: 150,
      topBarBottom: 48,
      viewportHeight: 800,
    }),
    0,
  );

  // Flipped-above slip (slipTop < spanTop) caps by slipTop rather than spanTop
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 110,
      slipBottom: 900,
      spanTop: 400,
      topBarBottom: 48,
      viewportHeight: 800,
    }),
    50,
  );

  // Negative topBarBottom clamps to 0 (safeTop = 12)
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 100,
      slipBottom: 950,
      spanTop: 62,
      topBarBottom: -20,
      viewportHeight: 800,
    }),
    50,
  );

  // Non-finite or zero viewport height -> safely return 0
  assert.equal(
    computeSlipScrollDelta({
      slipTop: Number.NaN,
      slipBottom: 900,
      spanTop: 200,
      topBarBottom: 48,
      viewportHeight: 800,
    }),
    0,
  );
  assert.equal(
    computeSlipScrollDelta({
      slipTop: 200,
      slipBottom: 900,
      spanTop: 100,
      topBarBottom: 48,
      viewportHeight: 0,
    }),
    0,
  );
});

test("clampSlipSize clamps width and height within desktop viewport bounds", () => {
  assert.deepEqual(
    clampSlipSize({ width: 620, height: 480 }, { maxWidth: 800, maxHeight: 700 }),
    { width: 620, height: 480 },
  );
  assert.deepEqual(
    clampSlipSize({ width: 120, height: 90 }, { maxWidth: 800, maxHeight: 700 }),
    { width: 320, height: 200 },
  );
  assert.deepEqual(
    clampSlipSize({ width: 1200, height: 950 }, { maxWidth: 740, maxHeight: 620 }),
    { width: 740, height: 620 },
  );
  assert.deepEqual(
    clampSlipSize({ width: 600, height: null }, { maxWidth: 800, maxHeight: 700 }),
    { width: 600, height: null },
  );
  assert.deepEqual(
    clampSlipSize({ width: Number.NaN, height: Number.POSITIVE_INFINITY }, { maxWidth: 800, maxHeight: 700 }),
    { width: 544, height: null },
  );
});

test("resolveSlipCardHeightStyle shrinks to fit on open while preserving stored max height", () => {
  assert.equal(resolveSlipCardHeightStyle(null, true), undefined);
  assert.equal(resolveSlipCardHeightStyle(undefined, false), undefined);
  assert.equal(resolveSlipCardHeightStyle(Number.NaN, true), undefined);

  assert.deepEqual(resolveSlipCardHeightStyle(520.4, true), {
    maxHeight: "min(520px, calc(100vh - 76px))",
  });
  assert.deepEqual(resolveSlipCardHeightStyle(520.4, false), {
    height: "min(520px, calc(100vh - 76px))",
    maxHeight: "min(520px, calc(100vh - 76px))",
  });
});

test("extractPointedAnchorText projects raw anchor slice into source_nikud when showNikud is true", () => {
  const maamar = makeSampleMaamar();
  // seg_index 3 has source_raw: "אמר־לו ה' לך לך" and source_nikud: "אָמַר־לוֹ ה׳ לֶךְ לְךָ"
  assert.equal(
    extractPointedAnchorText(maamar, 3, 0, 15, "אמר־לו ה' לך לך", true),
    "אָמַר־לוֹ ה׳ לֶךְ לְךָ",
  );
  assert.equal(
    extractPointedAnchorText(maamar, 3, 0, 6, "אמר־לו", true),
    "אָמַר־לוֹ",
  );
  assert.equal(
    extractPointedAnchorText(maamar, 3, 0, 15, "אמר־לו ה' לך לך", false),
    "אמר־לו ה' לך לך",
  );
  // Segment without source_nikud falls back cleanly to raw text
  assert.equal(
    extractPointedAnchorText(maamar, 2, 0, 5, "פתיחה", true),
    "פתיחה",
  );
  assert.equal(
    extractPointedAnchorText(maamar, 99, 0, 5, "פתיחה", true),
    "פתיחה",
  );
  assert.equal(
    extractPointedAnchorText(maamar, 3, 4, 4, "אמר־לו", true),
    "אמר־לו",
  );
});

test("shouldPulseOpenSlip matches only identical non-empty open citation/parallel/self-ref targets", () => {
  assert.equal(shouldPulseOpenSlip(null, { kind: "cit", id: "cit-a" }), false);
  assert.equal(shouldPulseOpenSlip({ kind: "cit", id: "cit-a" }, null), false);
  assert.equal(shouldPulseOpenSlip({ kind: "cit", id: "" }, { kind: "cit", id: "" }), false);

  assert.equal(shouldPulseOpenSlip({ kind: "cit", id: "cit-a" }, { kind: "cit", id: "cit-a" }), true);
  assert.equal(shouldPulseOpenSlip({ kind: "par", id: "par-1" }, { kind: "par", id: "par-1" }), true);
  assert.equal(shouldPulseOpenSlip({ kind: "sr", id: "sr-1" }, { kind: "sr", id: "sr-1" }), true);

  assert.equal(shouldPulseOpenSlip({ kind: "cit", id: "cit-a" }, { kind: "cit", id: "cit-b" }), false);
  assert.equal(shouldPulseOpenSlip({ kind: "cit", id: "x" }, { kind: "par", id: "x" }), false);
  assert.equal(shouldPulseOpenSlip({ kind: "par", id: "x" }, { kind: "sr", id: "x" }), false);
});

test("createSlipPulseDispatcher invokes registered handler and returns false when unregistered", () => {
  const dispatcher = createSlipPulseDispatcher();
  assert.equal(dispatcher.triggerIfOpen({ kind: "cit", id: "cit-a" }), false);

  const seen: string[] = [];
  dispatcher.register((target) => {
    const matched = shouldPulseOpenSlip({ kind: "cit", id: "cit-a" }, target);
    if (matched) seen.push(`${target.kind}:${target.id}`);
    return matched;
  });
  try {
    assert.equal(dispatcher.triggerIfOpen({ kind: "cit", id: "cit-b" }), false);
    assert.equal(dispatcher.triggerIfOpen({ kind: "par", id: "cit-a" }), false);
    assert.equal(dispatcher.triggerIfOpen({ kind: "cit", id: "cit-a" }), true);
    assert.equal(dispatcher.triggerIfOpen({ kind: "cit", id: "cit-a" }), true);
    assert.deepEqual(seen, ["cit:cit-a", "cit:cit-a"]);
  } finally {
    dispatcher.register(null);
  }
  assert.equal(dispatcher.triggerIfOpen({ kind: "cit", id: "cit-a" }), false);
});
