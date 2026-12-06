import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  normalizeExcerptSpans,
  normalizeDiyukSpan,
  highlightCitationExcerpt,
  buildCenteredExcerptPreview,
} from "../../web/citation-highlight.js";

function stripHtml(html) {
  return html
    .replace(/<[^>]+>/g, "")
    .replace(/&quot;/g, '"')
    .replace(/&gt;/g, ">")
    .replace(/&lt;/g, "<")
    .replace(/&amp;/g, "&");
}

function walkJsonFiles(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walkJsonFiles(full, out);
    else if (entry.name.endsWith(".json")) out.push(full);
  }
  return out;
}

test("normalizeExcerptSpans and normalizeDiyukSpan clamp, sort, and drop invalid or overlapping spans", () => {
  assert.deepEqual(normalizeExcerptSpans([[10, 15], [2, 8], [6, 12], [-3, 4], [20, 20], ["a", 5]], 18), [
    { start: 0, end: 4 },
    { start: 6, end: 12 },
  ]);
  assert.deepEqual(normalizeExcerptSpans([{ start: 4, end: 9 }], 100), [{ start: 4, end: 9 }]);
  assert.deepEqual(normalizeExcerptSpans(null, 50), []);

  assert.deepEqual(normalizeDiyukSpan([3, 12], 10), { start: 3, end: 10 });
  assert.deepEqual(normalizeDiyukSpan({ start: 2, end: 6 }, 10), { start: 2, end: 6 });
  assert.equal(normalizeDiyukSpan([8, 8], 20), null);
  assert.equal(normalizeDiyukSpan(null, 20), null);
});

test("highlightCitationExcerpt composes nested and partial quote + diyuk overlaps without crossed tags or unescaped HTML", () => {
  const alHaNissim =
    'בחנוכה <test> & "ציטוט": וְאַתָּה בְּרַחֲמֶֽיךָ הָרַבִּים עָמַֽדְתָּ לָהֶם בְּעֵת צָרָתָם רַֽבְתָּ אֶת־רִיבָם דַּֽנְתָּ אֶת־דִּינָם';
  const qStart = alHaNissim.indexOf("וְאַתָּה");
  const qEnd = alHaNissim.length;
  const dStart = alHaNissim.indexOf("רַֽבְתָּ");
  const dEnd = dStart + "רַֽבְתָּ אֶת־רִיבָם".length;

  // Nested diyuk inside quote
  const nestedHtml = highlightCitationExcerpt(alHaNissim, {
    quoteSpans: [[qStart, qEnd]],
    diyukSpan: [dStart, dEnd],
  });
  assert.match(nestedHtml, /&lt;test&gt; &amp; &quot;ציטוט&quot;:/);
  assert.match(nestedHtml, /<mark class="cit-quote-mark">וְאַתָּה[^<]*<\/mark>/);
  assert.match(nestedHtml, /<mark class="cit-quote-mark diyuk-mark">רַֽבְתָּ אֶת־רִיבָם<\/mark>/);
  assert.doesNotMatch(nestedHtml, /<mark[^>]*>(?:(?!<\/mark>).)*<mark/);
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
  assert.doesNotMatch(partialHtml, /<mark[^>]*>(?:(?!<\/mark>).)*<mark/);
  assert.equal(stripHtml(partialHtml), text);
});

test("buildCenteredExcerptPreview centers a <= 200-char window around late precomputed spans and falls back cleanly", () => {
  const prefix =
    "דָּבָר אַחֵר, לֹא שָׁלַוְתִּי מִבָּבֶל וְלֹא שָׁקַטְתִּי מִמָּדַי וְלֹא נַחְתִּי מִיָּוָן, וַיָּבֹא רֹגֶז בֶּאֱדוֹם. וְכָתְבוּ הַמְּפָרְשִׁים בַּאֲרִיכוּת גְּדוֹלָה עַל עִנְיַן אַרְבַּע גָּלֻיּוֹת אֵלּוּ שֶׁעָבְרוּ עַל יִשְׂרָאֵל בְּמֶשֶׁךְ הַדּוֹרוֹת וְשֶׁכָּל גָּלוּת וְגָלוּת הָיָה לָהּ טַעַם פְּנִימִי מְיֻחָד. ";
  const quoted = "בּוֹאוּ וּנְפַזֵּר עַצְמֵנוּ בֵּין הָאֻמּוֹת";
  const suffix =
    " שֶׁכָּל זְמַן שֶׁאָנוּ מְכֻנָּסִין הַשְּׁטָר מָצוּי לְהִגָּבוֹת מֵעָלֵינוּ בְּפַעַם אַחַת וְכֵן הָיָה לָהֶם בְּעֶצֶם הַדָּבָר.";
  const excerpt = `${prefix}אָמַר לָהֶם יְהוּדָה: ${quoted},${suffix}`;
  const qStart = excerpt.indexOf(quoted);
  const qEnd = qStart + quoted.length;

  const previewHtml = buildCenteredExcerptPreview(
    excerpt,
    { quoteSpans: [[qStart, qEnd]] },
    undefined,
    200
  );
  assert.match(previewHtml, /<mark class="cit-quote-mark">בּוֹאוּ וּנְפַזֵּר עַצְמֵנוּ בֵּין הָאֻמּוֹת<\/mark>/);
  const plain = stripHtml(previewHtml);
  assert.ok(plain.startsWith("…"));
  assert.ok(plain.endsWith("…"));
  assert.ok(plain.length <= 205, `Preview too long: ${plain.length}`);

  // Fallback without spans truncates cleanly from the start
  const fallback = buildCenteredExcerptPreview(excerpt, {}, undefined, 160);
  assert.doesNotMatch(fallback, /<mark/);
  const plainFallback = stripHtml(fallback);
  assert.ok(plainFallback.endsWith("…"));
  assert.ok(plainFallback.length <= 165);
});

test("corpus precomputed spans render across all 159 shards with zero corruption and high coverage", () => {
  const files = walkJsonFiles(path.resolve(import.meta.dirname, "../../data/maamarim"));
  let totalCitations = 0;
  let primaryQuoted = 0;
  let extraQuoted = 0;
  let diyukHighlighted = 0;

  for (const f of files) {
    const doc = JSON.parse(fs.readFileSync(f, "utf8"));
    for (const cit of doc.citations || []) {
      const ex = (cit.canonical_excerpt_he || "").trim();
      if (!ex) continue;
      totalCitations++;
      const qSpans = cit.quote_spans || null;
      const dSpan = cit.diyuk_check?.diyuk_span || null;
      if (Array.isArray(qSpans) && qSpans.length > 0) primaryQuoted++;
      if (dSpan) diyukHighlighted++;

      const html = highlightCitationExcerpt(cit.canonical_excerpt_he, {
        quoteSpans: qSpans,
        diyukSpan: dSpan,
      });
      assert.equal(stripHtml(html), cit.canonical_excerpt_he, `Corrupted text on ${doc.maamar_id} ${cit.citation_id}`);
      assert.doesNotMatch(html, /<mark[^>]*>(?:(?!<\/mark>).)*<mark/);

      for (const ea of cit.extra_anchors || []) {
        const eaEx = ea.excerpt_he || cit.canonical_excerpt_he;
        if (Array.isArray(ea.quote_spans) && ea.quote_spans.length > 0) {
          extraQuoted++;
          const eaHtml = highlightCitationExcerpt(eaEx, {
            quoteSpans: ea.quote_spans,
            diyukSpan: ea.excerpt_he ? null : dSpan,
          });
          assert.equal(stripHtml(eaHtml), eaEx);
          assert.doesNotMatch(eaHtml, /<mark[^>]*>(?:(?!<\/mark>).)*<mark/);
        }
      }
    }
  }

  assert.ok(totalCitations > 2000);
  assert.ok(primaryQuoted >= 1700, `Expected >= 1700 precomputed primary quote_spans, got ${primaryQuoted}`);
  assert.ok(extraQuoted >= 200, `Expected >= 200 precomputed extra_anchors quote_spans, got ${extraQuoted}`);
  assert.ok(diyukHighlighted >= 90, `Expected >= 90 precomputed diyuk_span entries, got ${diyukHighlighted}`);
});
