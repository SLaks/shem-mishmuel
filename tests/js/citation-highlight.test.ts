import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

import {
  buildCenteredExcerptPreview,
  highlightCitationExcerpt,
  normalizeDiyukSpan,
  normalizeExcerptSpans,
} from "../../web/citation-highlight.js";

type RawSpan = readonly [number, number];

interface ExtraAnchor {
  readonly excerpt_he?: string | null;
  readonly quote_spans?: readonly RawSpan[] | null;
}

interface Citation {
  readonly citation_id: string;
  readonly canonical_excerpt_he?: string | null;
  readonly quote_spans?: readonly RawSpan[] | null;
  readonly diyuk_check?: { readonly diyuk_span?: RawSpan | null } | null;
  readonly extra_anchors?: readonly ExtraAnchor[] | null;
}

interface MaamarShard {
  readonly maamar_id: string;
  readonly citations?: readonly Citation[] | null;
}

const CORPUS_DIR = path.resolve(import.meta.dirname, "../../data/maamarim");

/** Matches a `<mark>` opened before the previous one was closed (crossed/nested tags). */
const NESTED_MARK_RE = /<mark[^>]*>(?:(?!<\/mark>).)*<mark/;

function stripHtml(html: string): string {
  return html
    .replace(/<[^>]+>/g, "")
    .replace(/&quot;/g, '"')
    .replace(/&gt;/g, ">")
    .replace(/&lt;/g, "<")
    .replace(/&amp;/g, "&");
}

function listJsonFiles(dir: string): string[] {
  return fs
    .readdirSync(dir, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile() && entry.name.endsWith(".json"))
    .map((entry) => path.join(entry.parentPath, entry.name));
}

function readShard(file: string): MaamarShard {
  return JSON.parse(fs.readFileSync(file, "utf8")) as MaamarShard;
}

test("normalizeExcerptSpans and normalizeDiyukSpan clamp, sort, and drop invalid or overlapping spans", () => {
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
      { start: 0, end: 4 },
      { start: 6, end: 12 },
    ],
  );
  assert.deepEqual(normalizeExcerptSpans([{ start: 4, end: 9 }], 100), [{ start: 4, end: 9 }]);
  assert.deepEqual(normalizeExcerptSpans(null, 50), []);

  assert.deepEqual(normalizeDiyukSpan([3, 12], 10), { start: 3, end: 10 });
  assert.deepEqual(normalizeDiyukSpan({ start: 2, end: 6 }, 10), { start: 2, end: 6 });
  assert.equal(normalizeDiyukSpan([8, 8], 20), null);
  assert.equal(normalizeDiyukSpan(null, 20), null);
});

test("highlightCitationExcerpt composes nested and partial quote + diyuk overlaps without crossed tags or unescaped HTML", () => {
  const alHaNissim =
    'בחנוכה <test> & "ציטוט": וְאַתָּה בְּרַחֲמֶֽיךָ הָרַבִּים עָמַֽדְתָּ לָהֶם בְּעֵת צָרָתָם רַֽבְתָּ אֶת־רִיבָם דַּֽנְתָּ אֶת־דִּינָם';
  const qStart = alHaNissim.indexOf("וְאַתָּה");
  const qEnd = alHaNissim.length;
  const dStart = alHaNissim.indexOf("רַֽבְתָּ");
  const dEnd = dStart + "רַֽבְתָּ אֶת־רִיבָם".length;

  // Nested diyuk inside quote
  const nestedHtml = highlightCitationExcerpt(alHaNissim, {
    quoteSpans: [[qStart, qEnd]],
    diyukSpan: [dStart, dEnd],
  });
  assert.match(nestedHtml, /&lt;test&gt; &amp; &quot;ציטוט&quot;:/);
  assert.match(nestedHtml, /<mark class="cit-quote-mark">וְאַתָּה[^<]*<\/mark>/);
  assert.match(nestedHtml, /<mark class="cit-quote-mark diyuk-mark">רַֽבְתָּ אֶת־רִיבָם<\/mark>/);
  assert.doesNotMatch(nestedHtml, NESTED_MARK_RE);
  assert.equal(stripHtml(nestedHtml), alHaNissim);

  // Partial overlap across quote boundary
  const text = "אחד שתים שלוש ארבע חמש שש שבע";
  const partialHtml = highlightCitationExcerpt(text, {
    quoteSpans: [[text.indexOf("שתים"), text.indexOf("ארבע") + 4]],
    diyukSpan: [text.indexOf("שלוש"), text.indexOf("חמש") + 3],
  });
  assert.match(partialHtml, /<mark class="cit-quote-mark">שתים <\/mark>/);
  assert.match(partialHtml, /<mark class="cit-quote-mark diyuk-mark">שלוש ארבע<\/mark>/);
  assert.match(partialHtml, /<mark class="diyuk-mark"> חמש<\/mark>/);
  assert.doesNotMatch(partialHtml, NESTED_MARK_RE);
  assert.equal(stripHtml(partialHtml), text);
});

test("buildCenteredExcerptPreview centers a <= 200-char window around late precomputed spans and falls back cleanly", () => {
  const prefix =
    "דָּבָר אַחֵר, לֹא שָׁלַוְתִּי מִבָּבֶל וְלֹא שָׁקַטְתִּי מִמָּדַי וְלֹא נַחְתִּי מִיָּוָן, וַיָּבֹא רֹגֶז בֶּאֱדוֹם. וְכָתְבוּ הַמְּפָרְשִׁים בַּאֲרִיכוּת גְּדוֹלָה עַל עִנְיַן אַרְבַּע גָּלֻיּוֹת אֵלּוּ שֶׁעָבְרוּ עַל יִשְׂרָאֵל בְּמֶשֶׁךְ הַדּוֹרוֹת וְשֶׁכָּל גָּלוּת וְגָלוּת הָיָה לָהּ טַעַם פְּנִימִי מְיֻחָד. ";
  const quoted = "בּוֹאוּ וּנְפַזֵּר עַצְמֵנוּ בֵּין הָאֻמּוֹת";
  const suffix =
    " שֶׁכָּל זְמַן שֶׁאָנוּ מְכֻנָּסִין הַשְּׁטָר מָצוּי לְהִגָּבוֹת מֵעָלֵינוּ בְּפַעַם אַחַת וְכֵן הָיָה לָהֶם בְּעֶצֶם הַדָּבָר.";
  const excerpt = `${prefix}אָמַר לָהֶם יְהוּדָה: ${quoted},${suffix}`;
  const qStart = excerpt.indexOf(quoted);
  const qEnd = qStart + quoted.length;

  const previewHtml = buildCenteredExcerptPreview(excerpt, { quoteSpans: [[qStart, qEnd]] }, undefined, 200);
  assert.match(previewHtml, /<mark class="cit-quote-mark">בּוֹאוּ וּנְפַזֵּר עַצְמֵנוּ בֵּין הָאֻמּוֹת<\/mark>/);
  const plain = stripHtml(previewHtml);
  assert.ok(plain.startsWith("…"));
  assert.ok(plain.endsWith("…"));
  assert.ok(plain.length <= 205, `Preview too long: ${String(plain.length)}`);

  // Fallback without spans truncates cleanly from the start
  const fallback = buildCenteredExcerptPreview(excerpt, {}, undefined, 160);
  assert.doesNotMatch(fallback, /<mark/);
  const plainFallback = stripHtml(fallback);
  assert.ok(plainFallback.endsWith("…"));
  assert.ok(plainFallback.length <= 165);
});

test("corpus precomputed spans render across all shards with zero corruption and high coverage", () => {
  let totalCitations = 0;
  let primaryQuoted = 0;
  let extraQuoted = 0;
  let diyukHighlighted = 0;

  for (const file of listJsonFiles(CORPUS_DIR)) {
    const doc = readShard(file);
    for (const cit of doc.citations ?? []) {
      const excerpt = cit.canonical_excerpt_he ?? "";
      if (!excerpt.trim()) continue;
      totalCitations++;
      const qSpans = cit.quote_spans ?? null;
      const dSpan = cit.diyuk_check?.diyuk_span ?? null;
      if (qSpans !== null && qSpans.length > 0) primaryQuoted++;
      if (dSpan !== null) diyukHighlighted++;

      const html = highlightCitationExcerpt(excerpt, { quoteSpans: qSpans, diyukSpan: dSpan });
      assert.equal(stripHtml(html), excerpt, `Corrupted text on ${doc.maamar_id} ${cit.citation_id}`);
      assert.doesNotMatch(html, NESTED_MARK_RE);

      for (const anchor of cit.extra_anchors ?? []) {
        const anchorSpans = anchor.quote_spans ?? [];
        if (anchorSpans.length === 0) continue;
        extraQuoted++;
        const anchorExcerpt = anchor.excerpt_he || excerpt;
        const anchorHtml = highlightCitationExcerpt(anchorExcerpt, {
          quoteSpans: anchorSpans,
          diyukSpan: anchor.excerpt_he ? null : dSpan,
        });
        assert.equal(stripHtml(anchorHtml), anchorExcerpt);
        assert.doesNotMatch(anchorHtml, NESTED_MARK_RE);
      }
    }
  }

  assert.ok(totalCitations > 2000);
  assert.ok(primaryQuoted >= 1700, `Expected >= 1700 precomputed primary quote_spans, got ${String(primaryQuoted)}`);
  assert.ok(extraQuoted >= 200, `Expected >= 200 precomputed extra_anchors quote_spans, got ${String(extraQuoted)}`);
  assert.ok(diyukHighlighted >= 90, `Expected >= 90 precomputed diyuk_span entries, got ${String(diyukHighlighted)}`);
});
