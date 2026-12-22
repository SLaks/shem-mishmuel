import assert from "node:assert/strict";
import { test } from "node:test";

import {
  buildCenteredExcerptPreviewRuns,
  buildExcerptHighlightRuns,
  normalizeDiyukSpan,
  normalizeExcerptSpans,
} from "../../web/citation-highlight.js";
import type { ExcerptHighlightRun } from "../../web/citation-highlight.js";
import { SAMPLE_MAAMAR } from "./fixtures/sampleMaamar.ts";

function joinRuns(runs: readonly ExcerptHighlightRun[]): string {
  return runs.map((r) => r.text).join("");
}

function assertNonEmptyRuns(runs: readonly ExcerptHighlightRun[], label: string): void {
  for (const run of runs) {
    assert.ok(run.text.length > 0, `Empty run emitted in ${label}`);
  }
}

test("normalizeExcerptSpans and normalizeDiyukSpan clamp, sort, drop invalid spans, and coalesce partially overlapping intervals", () => {
  assert.deepEqual(
    normalizeExcerptSpans(
      [
        [10, 15],
        [2, 8],
        [6, 12],
        [-3, 4],
        [20, 20],
        ["a", 5],
      ],
      18,
    ),
    [
      { start: 0, end: 15 },
    ],
  );
  // Disjoint intervals stay separate while overlapping intervals merge into their exact union
  assert.deepEqual(
    normalizeExcerptSpans(
      [
        [1, 5],
        [3, 8],
        [11, 14],
      ],
      18,
    ),
    [
      { start: 1, end: 8 },
      { start: 11, end: 14 },
    ],
  );
  assert.deepEqual(normalizeExcerptSpans([{ start: 4, end: 9 }], 100), [{ start: 4, end: 9 }]);
  assert.deepEqual(normalizeExcerptSpans(null, 50), []);

  assert.deepEqual(normalizeDiyukSpan([3, 12], 10), { start: 3, end: 10 });
  assert.deepEqual(normalizeDiyukSpan({ start: 2, end: 6 }, 10), { start: 2, end: 6 });
  assert.equal(normalizeDiyukSpan([8, 8], 20), null);
  assert.equal(normalizeDiyukSpan(null, 20), null);
});

test("buildExcerptHighlightRuns composes nested and partial quote + diyuk overlaps without dropping or altering characters", () => {
  const alHaNissim =
    'בחנוכה <test> & "ציטוט": וְאַתָּה בְּרַחֲמֶֽיךָ הָרַבִּים עָמַֽדְתָּ לָהֶם בְּעֵת צָרָתָם רַֽבְתָּ אֶת־רִיבָם דַּֽנְתָּ אֶת־דִּינָם';
  const qStart = alHaNissim.indexOf("וְאַתָּה");
  const qEnd = alHaNissim.length;
  const dStart = alHaNissim.indexOf("רַֽבְתָּ");
  const dEnd = dStart + "רַֽבְתָּ אֶת־רִיבָם".length;

  // Nested diyuk inside quote
  const nestedRuns = buildExcerptHighlightRuns(alHaNissim, {
    quoteSpans: [[qStart, qEnd]],
    diyukSpan: [dStart, dEnd],
  });
  assertNonEmptyRuns(nestedRuns, "nestedRuns");
  assert.equal(joinRuns(nestedRuns), alHaNissim);
  assert.deepEqual(
    nestedRuns.map((r) => [r.isQuote, r.isDiyuk]),
    [
      [false, false],
      [true, false],
      [true, true],
      [true, false],
    ],
  );
  assert.equal(nestedRuns[0]?.text, 'בחנוכה <test> & "ציטוט": ');
  assert.equal(nestedRuns[2]?.text, "רַֽבְתָּ אֶת־רִיבָם");

  // Partial overlap across quote boundary
  const text = "אחד שתים שלוש ארבע חמש שש שבע";
  const partialRuns = buildExcerptHighlightRuns(text, {
    quoteSpans: [[text.indexOf("שתים"), text.indexOf("ארבע") + 4]],
    diyukSpan: [text.indexOf("שלוש"), text.indexOf("חמש") + 3],
  });
  assertNonEmptyRuns(partialRuns, "partialRuns");
  assert.equal(joinRuns(partialRuns), text);
  assert.deepEqual(partialRuns, [
    { text: "אחד ", isQuote: false, isDiyuk: false },
    { text: "שתים ", isQuote: true, isDiyuk: false },
    { text: "שלוש ארבע", isQuote: true, isDiyuk: true },
    { text: " חמש", isQuote: false, isDiyuk: true },
    { text: " שש שבע", isQuote: false, isDiyuk: false },
  ]);
});

test("buildCenteredExcerptPreviewRuns centers a <= 200-char window around late precomputed spans and falls back cleanly", () => {
  const prefix =
    "דָּבָר אַחֵר, לֹא שָׁלַוְתִּי מִבָּבֶל וְלֹא שָׁקַטְתִּי מִמָּדַי וְלֹא נַחְתִּי מִיָּוָן, וַיָּבֹא רֹגֶז בֶּאֱדוֹם. וְכָתְבוּ הַמְּפָרְשִׁים בַּאֲרִיכוּת גְּדוֹלָה עַל עִנְיַן אַרְבַּע גָּלֻיּוֹת אֵלּוּ שֶׁעָבְרוּ עַל יִשְׂרָאֵל בְּמֶשֶׁךְ הַדּוֹרוֹת וְשֶׁכָּל גָּלוּת וְגָלוּת הָיָה לָהּ טַעַם פְּנִימִי מְיֻחָד. ";
  const quoted = "בּוֹאוּ וּנְפַזֵּר עַצְמֵנוּ בֵּין הָאֻמּוֹת";
  const suffix =
    " שֶׁכָּל זְמַן שֶׁאָנוּ מְכֻנָּסִין הַשְּׁטָר מָצוּי לְהִגָּבוֹת מֵעָלֵינוּ בְּפַעַם אַחַת וְכֵן הָיָה לָהֶם בְּעֶצֶם הַדָּבָר.";
  const excerpt = `${prefix}אָמַר לָהֶם יְהוּדָה: ${quoted},${suffix}`;
  const qStart = excerpt.indexOf(quoted);
  const qEnd = qStart + quoted.length;

  const previewRuns = buildCenteredExcerptPreviewRuns(excerpt, { quoteSpans: [[qStart, qEnd]] }, 200);
  assertNonEmptyRuns(previewRuns, "previewRuns");
  assert.ok(
    previewRuns.some((r) => r.isQuote && !r.isDiyuk && r.text === quoted),
    "expected exact quoted phrase run in preview",
  );
  const plain = joinRuns(previewRuns);
  assert.ok(plain.startsWith("…"));
  assert.ok(plain.endsWith("…"));
  assert.ok(plain.length <= 205, `Preview too long: ${String(plain.length)}`);

  // Fallback without spans truncates cleanly from the start with zero highlight flags
  const fallback = buildCenteredExcerptPreviewRuns(excerpt, {}, 160);
  assertNonEmptyRuns(fallback, "fallback");
  assert.ok(fallback.every((r) => !r.isQuote && !r.isDiyuk));
  const plainFallback = joinRuns(fallback);
  assert.ok(plainFallback.endsWith("…"));
  assert.ok(plainFallback.length <= 165);
});

test("fixture citation spans partition cleanly with zero corruption across primary, diyuk, and extra anchors", () => {
  const doc = SAMPLE_MAAMAR;
  let checked = 0;

  for (const cit of doc.citations ?? []) {
    const excerpt = cit.canonical_excerpt_he ?? "";
    if (!excerpt.trim()) continue;
    checked++;
    const runs = buildExcerptHighlightRuns(excerpt, {
      quoteSpans: cit.quote_spans ?? null,
      diyukSpan: cit.diyuk_check?.diyuk_span ?? null,
    });
    assertNonEmptyRuns(runs, `${doc.maamar_id} ${cit.citation_id}`);
    assert.equal(joinRuns(runs), excerpt, `Corrupted text on ${doc.maamar_id} ${cit.citation_id}`);

    for (const anchor of cit.extra_anchors ?? []) {
      const anchorSpans = anchor.quote_spans ?? [];
      if (anchorSpans.length === 0) continue;
      const anchorExcerpt = anchor.excerpt_he || excerpt;
      const anchorRuns = buildExcerptHighlightRuns(anchorExcerpt, {
        quoteSpans: anchorSpans,
        diyukSpan: anchor.excerpt_he ? null : (cit.diyuk_check?.diyuk_span ?? null),
      });
      assertNonEmptyRuns(anchorRuns, `${doc.maamar_id} ${cit.citation_id} anchor`);
      assert.equal(joinRuns(anchorRuns), anchorExcerpt);
    }
  }

  // Exact run assertions guard SAMPLE_MAAMAR fixture offsets against drift.
  const cit1 = doc.citations?.[0];
  assert.ok(cit1?.canonical_excerpt_he);
  const cit1Runs = buildExcerptHighlightRuns(cit1.canonical_excerpt_he, {
    quoteSpans: cit1.quote_spans ?? null,
    diyukSpan: cit1.diyuk_check?.diyuk_span ?? null,
  });
  assert.equal(
    cit1Runs
      .filter((r) => r.isQuote)
      .map((r) => r.text)
      .join(""),
    "וַיְכֻלּוּ הַשָּׁמַיִם",
  );
  assert.equal(
    cit1Runs
      .filter((r) => r.isDiyuk)
      .map((r) => r.text)
      .join(""),
    "וַיְכֻלּוּ",
  );

  const cit2 = doc.citations?.[1];
  assert.ok(cit2?.canonical_excerpt_he);
  const cit2Runs = buildExcerptHighlightRuns(cit2.canonical_excerpt_he, {
    quoteSpans: cit2.quote_spans ?? null,
  });
  assert.ok(cit2Runs.some((r) => r.isQuote && r.text === "וַיִּנָּפַשׁ"));

  const cit3 = doc.citations?.[2];
  assert.ok(cit3?.canonical_excerpt_he);
  const cit3Runs = buildExcerptHighlightRuns(cit3.canonical_excerpt_he, {
    quoteSpans: cit3.quote_spans ?? null,
  });
  assert.ok(cit3Runs.some((r) => r.isQuote && r.text === "שְׁכֶם מָקוֹם מוּכָן לְפֻרְעָנוּת"));

  const extra = cit3.extra_anchors?.[0];
  assert.ok(extra?.excerpt_he);
  const extraRuns = buildExcerptHighlightRuns(extra.excerpt_he, {
    quoteSpans: extra.quote_spans ?? null,
  });
  assert.ok(extraRuns.some((r) => r.isQuote && r.text === "צוּרָה שְׁלֵימָה בִּפְנֵי עַצְמָהּ"));

  assert.equal(checked, 3);
});

/* --------------------------------------------------------------------------
   Corner cases
   -------------------------------------------------------------------------- */

test("span normalization rejects non-finite / non-positive maxLen, floats, and malformed shapes", () => {
  assert.deepEqual(normalizeExcerptSpans([[0, 3]], 0), []);
  assert.deepEqual(normalizeExcerptSpans([[0, 3]], Number.NaN), []);
  assert.deepEqual(normalizeExcerptSpans([[0, 3]], Number.POSITIVE_INFINITY), []);
  assert.deepEqual(normalizeExcerptSpans([], 10), []);
  assert.deepEqual(normalizeExcerptSpans("0,3", 10), []);
  assert.deepEqual(
    normalizeExcerptSpans([[0.5, 3], [1, 2, 3], [4], { start: "1", end: 3 }, null, 7, [5, 3]], 10),
    [],
  );
  assert.equal(normalizeDiyukSpan([0, 3], -1), null);
  assert.equal(normalizeDiyukSpan("0-3", 10), null);
  assert.equal(normalizeDiyukSpan([20, 30], 10), null, "a span fully beyond the text clamps to empty");
});

test("touching spans stay separate and identical duplicates collapse", () => {
  assert.deepEqual(
    normalizeExcerptSpans(
      [
        [3, 6],
        [0, 3],
        [0, 3],
      ],
      10,
    ),
    [
      { start: 0, end: 3 },
      { start: 3, end: 6 },
    ],
  );
  const runs = buildExcerptHighlightRuns("אבגדהו", { quoteSpans: [[0, 3], [3, 6]] });
  assert.deepEqual(runs, [
    { text: "אבג", isQuote: true, isDiyuk: false },
    { text: "דהו", isQuote: true, isDiyuk: false },
  ]);
});

test("buildExcerptHighlightRuns handles empty input, null options, diyuk-only, and full-coverage spans", () => {
  assert.deepEqual(buildExcerptHighlightRuns("", { quoteSpans: [[0, 1]] }), []);
  assert.deepEqual(buildExcerptHighlightRuns(null), []);
  assert.deepEqual(buildExcerptHighlightRuns(undefined, null), []);
  assert.deepEqual(buildExcerptHighlightRuns("a<b", null), [{ text: "a<b", isQuote: false, isDiyuk: false }]);
  assert.deepEqual(buildExcerptHighlightRuns("abcdef", { diyukSpan: { start: 2, end: 4 } }), [
    { text: "ab", isQuote: false, isDiyuk: false },
    { text: "cd", isQuote: false, isDiyuk: true },
    { text: "ef", isQuote: false, isDiyuk: false },
  ]);
  assert.deepEqual(buildExcerptHighlightRuns("abc", { quoteSpans: [[0, 3]], diyukSpan: [0, 3] }), [
    { text: "abc", isQuote: true, isDiyuk: true },
  ]);
});

test("buildCenteredExcerptPreviewRuns returns the whole partitioned text when it fits", () => {
  assert.deepEqual(buildCenteredExcerptPreviewRuns("", {}), []);
  assert.deepEqual(buildCenteredExcerptPreviewRuns(null), []);
  const short = "קצר מאוד";
  assert.deepEqual(buildCenteredExcerptPreviewRuns(short, { quoteSpans: [[0, 3]] }, 200), [
    { text: "קצר", isQuote: true, isDiyuk: false },
    { text: " מאוד", isQuote: false, isDiyuk: false },
  ]);
  assert.deepEqual(buildCenteredExcerptPreviewRuns("x".repeat(200), {}, 200), [
    { text: "x".repeat(200), isQuote: false, isDiyuk: false },
  ]);
});

test("buildCenteredExcerptPreviewRuns does not double an existing trailing ellipsis and hard-cuts unspaced text", () => {
  const withEllipsis = `${"מילה ".repeat(30)}…${"ז".repeat(100)}`;
  const cutAtEllipsis = joinRuns(buildCenteredExcerptPreviewRuns(withEllipsis.replace(/ /g, "_"), {}, 151));
  assert.ok(cutAtEllipsis.endsWith("…"));
  assert.ok(!cutAtEllipsis.endsWith("……"));

  const noSpaces = "א".repeat(300);
  const hard = joinRuns(buildCenteredExcerptPreviewRuns(noSpaces, {}, 100));
  assert.equal(hard, `${"א".repeat(100)}…`);

  const dots = `${"ב".repeat(97)}...${"ג".repeat(50)}`;
  assert.equal(joinRuns(buildCenteredExcerptPreviewRuns(dots, {}, 100)), `${"ב".repeat(97)}...`);
});

test("buildCenteredExcerptPreviewRuns omits the leading ellipsis for an early focus and the trailing one for a late focus", () => {
  const words = Array.from({ length: 80 }, (_, i) => `w${String(i)}`).join(" ");
  const earlyRuns = buildCenteredExcerptPreviewRuns(words, { quoteSpans: [[0, 2]] }, 120);
  const early = joinRuns(earlyRuns);
  assert.ok(!early.startsWith("…"));
  assert.ok(early.endsWith("…"));
  assert.deepEqual(earlyRuns[0], { text: "w0", isQuote: true, isDiyuk: false });

  const lastStart = words.lastIndexOf("w79");
  const lateRuns = buildCenteredExcerptPreviewRuns(words, { quoteSpans: [[lastStart, words.length]] }, 120);
  const late = joinRuns(lateRuns);
  assert.ok(late.startsWith("…"));
  assert.ok(!late.endsWith("…"));
  assert.deepEqual(lateRuns.at(-1), { text: "w79", isQuote: true, isDiyuk: false });
});

test("buildCenteredExcerptPreviewRuns centers on a diyuk-only span and clips spans that leave the window", () => {
  const words = Array.from({ length: 120 }, (_, i) => `t${String(i)}`).join(" ");
  const target = words.indexOf("t60 ");
  const previewRuns = buildCenteredExcerptPreviewRuns(
    words,
    { quoteSpans: [[target - 30, target - 20], [words.length - 4, words.length]], diyukSpan: [target, target + 3] },
    120,
  );
  assertNonEmptyRuns(previewRuns, "previewRuns");
  assert.ok(previewRuns.some((r) => !r.isQuote && r.isDiyuk && r.text === "t60"));
  assert.ok(!previewRuns.some((r) => (r.isQuote || r.isDiyuk) && r.text.includes("t119")), "out-of-window quote spans are dropped");
  const plain = joinRuns(previewRuns);
  assert.ok(plain.length <= 125, `preview too long: ${String(plain.length)}`);
  assert.ok(words.includes(plain.replace(/^…|…$/g, "")), "preview is a contiguous slice of the source");

  const diyukOnly = buildCenteredExcerptPreviewRuns(words, { diyukSpan: [target, target + 3] }, 120);
  assert.ok(diyukOnly.some((r) => !r.isQuote && r.isDiyuk && r.text === "t60"));
});
