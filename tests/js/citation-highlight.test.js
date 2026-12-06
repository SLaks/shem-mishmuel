import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  findQuotedSpans,
  findDiyukSpan,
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

test("skips short excerpts (< 12 words) while preserving diyuk highlighting", () => {
  const excerpt = "וַיְכֻלּ֛וּ הַשָּׁמַ֥יִם וְהָאָ֖רֶץ וְכׇל־צְבָאָֽם׃";
  const spans = findQuotedSpans(excerpt, "ויכלו השמים וגו'", {
    citationMode: "direct_quote",
  });
  assert.deepEqual(spans, []);

  const html = highlightCitationExcerpt(excerpt, {
    anchorText: "ויכלו השמים וגו'",
    citationMode: "direct_quote",
    diyukPhrase: "ויכלו מלשון התכללות",
  });
  assert.match(html, /^<mark class="diyuk-mark">וַיְכֻלּ֛וּ<\/mark>/);
  assert.doesNotMatch(html, /cit-quote-mark/);
  assert.equal(stripHtml(html), excerpt);
});

test("skips whole-excerpt quotes (>80% coverage or <5 surrounding context words)", () => {
  const excerpt =
    "וַיִּשְׂאוּ בְנֵי יִשְׂרָאֵל. שֶׁהָיוּ צְרִיכִים מִכָּאן וָאֵילָךְ לִהְיוֹתָם עִם בְּנֵי יִשְׂרָאֵל לְהִשְׂתָּרֵר עִם אֱלֹהִים וְעִם אֲנָשִׁים הַמִּתְקוֹמְמִים בְּלֶכְתָּם עַתָּה אֶל אַדְמַת נֵכָר.";
  const anchor =
    "הספורנו בפרשת ויגש מ\"ו פסוק ה' וישאו בני ישראל, שהיו צריכין מכאן ואילך להיותם עם בני ישראל להשתרר עם אלקים ועם אנשים המתקוממים בלכתם עתה אל אדמת נכר עכ\"ל";
  const spans = findQuotedSpans(excerpt, anchor, { citationMode: "direct_quote" });
  assert.deepEqual(spans, []);
});

test("highlights longer Tanach quote despite plene/defective differences and 1-char typo (לכחך/לכתך)", () => {
  const excerpt =
    "הָלֹ֡ךְ וְֽקָרָ֩אתָ֩ בְאׇזְנֵ֨י יְרוּשָׁלַ֜͏ִם לֵאמֹ֗ר כֹּ֚ה אָמַ֣ר יְהֹוָ֔ה זָכַ֤רְתִּי לָךְ֙ חֶ֣סֶד נְעוּרַ֔יִךְ אַהֲבַ֖ת כְּלוּלֹתָ֑יִךְ לֶכְתֵּ֤ךְ אַֽחֲרַי֙ בַּמִּדְבָּ֔ר בְּאֶ֖רֶץ לֹ֥א זְרוּעָֽה׃";
  const anchor = "זכרתי לך חסד נעוריך אהבת כלילותיך לכחך אחרי במדבר בארץ לא זרועה";
  const spans = findQuotedSpans(excerpt, anchor, { citationMode: "direct_quote" });
  assert.equal(spans.length, 1);
  const hit = excerpt.slice(spans[0].start, spans[0].end);
  assert.ok(hit.startsWith("זָכַ֤רְתִּי"));
  assert.ok(hit.endsWith("זְרוּעָֽה"));
  assert.ok(!hit.includes("יְרוּשָׁלַ"));
});

test("handles Piotrkow apocopation, inline parenthetical notes, and Keri/Ketiv brackets", () => {
  const rashiEx =
    "ועשית כל מלאכתך. כְּשֶׁתָּבֹא שַׁבָּת יְהֵא בְעֵינֶיךָ כְּאִלּוּ כָּל מְלַאכְתְּךָ עֲשׂוּיָה, שֶׁלֹּא תְהַרְהֵר אַחַר מְלָאכָה (שם):";
  const rashiSpans = findQuotedSpans(rashiEx, "כל מלאכתך עשוי'", {
    citationMode: "paraphrase",
  });
  assert.equal(rashiSpans.length, 1);
  assert.equal(rashiEx.slice(rashiSpans[0].start, rashiSpans[0].end), "כָּל מְלַאכְתְּךָ עֲשׂוּיָה");

  const ex34 =
    "נֹצֵ֥ר*(בספרי תימן נֹצֵ֥ר בנו״ן רגילה) חֶ֙סֶד֙ לָאֲלָפִ֔ים נֹשֵׂ֥א עָוֺ֛ן וָפֶ֖שַׁע וְחַטָּאָ֑ה וְנַקֵּה֙ לֹ֣א יְנַקֶּ֔ה פֹּקֵ֣ד ׀ עֲוֺ֣ן אָב֗וֹת עַל־בָּנִים֙ וְעַל־בְּנֵ֣י בָנִ֔ים עַל־שִׁלֵּשִׁ֖ים וְעַל־רִבֵּעִֽים׃";
  const ex34Spans = findQuotedSpans(ex34, "נוצר חסד", { citationMode: "direct_quote" });
  assert.equal(ex34Spans.length, 1);
  assert.match(ex34.slice(ex34Spans[0].start, ex34Spans[0].end), /^נֹצֵ֥ר.*חֶ֙סֶד֙$/);

  const estherEx =
    "קִיְּמ֣וּ (וקבל) [וְקִבְּל֣וּ] הַיְּהוּדִים֩ ׀ עֲלֵיהֶ֨ם ׀ וְעַל־זַרְעָ֜ם וְעַ֨ל כׇּל־הַנִּלְוִ֤ים עֲלֵיהֶם֙ וְלֹ֣א יַעֲב֔וֹר לִהְי֣וֹת עֹשִׂ֗ים אֵ֣ת שְׁנֵ֤י הַיָּמִים֙ הָאֵ֔לֶּה כִּכְתָבָ֖ם וְכִזְמַנָּ֑ם בְּכׇל־שָׁנָ֖ה וְשָׁנָֽה׃";
  const estherSpans = findQuotedSpans(estherEx, "קיימו וקבלו", { citationMode: "direct_quote" });
  assert.equal(estherSpans.length, 1);
  assert.equal(estherEx.slice(estherSpans[0].start, estherSpans[0].end), "קִיְּמ֣וּ (וקבל) [וְקִבְּל֣וּ]");
});

test("expands seg.rashei_tevos inside activeAnchor offsets (Mishnah Berakhot 9:5)", () => {
  const excerpt =
    "חַיָּב אָדָם לְבָרֵךְ עַל הָרָעָה כְּשֵׁם שֶׁהוּא מְבָרֵךְ עַל הַטּוֹבָה, שֶׁנֶּאֱמַר (דברים ו) וְאָהַבְתָּ אֵת יְיָ אֱלֹהֶיךָ בְּכָל לְבָבְךָ וּבְכָל נַפְשְׁךָ וּבְכָל מְאֹדֶךָ. בְּכָל לְבָבְךָ, בִּשְׁנֵי יְצָרֶיךָ, בְּיֵצֶר טוֹב וּבְיֵצֶר רָע. וּבְכָל נַפְשְׁךָ, אֲפִלּוּ הוּא נוֹטֵל אֶת נַפְשֶׁךָ.";
  const anchor = 'דלבבכם הפירוש שני לבבות יצ"ט ויצה"ר';
  const rt = [
    { char_start: 94, char_end: 98, abbr: 'יצ"ט', expanded_he: "יצר טוב" },
    { char_start: 99, char_end: 105, abbr: 'ויצה"ר', expanded_he: "ויצר הרע" },
  ];
  const spans = findQuotedSpans(excerpt, anchor, {
    segRasheiTevos: rt,
    anchorStart: 70,
    anchorEnd: 105,
    citationMode: "paraphrase",
  });
  assert.equal(spans.length, 1);
  assert.equal(
    excerpt.slice(spans[0].start, spans[0].end),
    "בִּשְׁנֵי יְצָרֶיךָ, בְּיֵצֶר טוֹב וּבְיֵצֶר רָע"
  );
});

test("produces monotonic non-overlapping multi-spans and rejects cross-ordered false secondary hits", () => {
  const excerpt =
    "...ואייר בשנה ויד שמאל בנפש. המליך אות ז' וקשר לו כתר וצר בו תאומים בעולם וסיון בשנה ורגל ימין בנפש. המליך אות ח' וקשר לו כתר וצר בו סרטן בעולם ותמוז בשנה ורגל שמאל בנפש. המליך אות ט' וקשר לו כתר וצר בו אריה בעולם ואב בשנה וכוליא ימין בנפש. המליך אות י' וקשר לו כתר וצר בו בתולה בעולם ואלול בשנה וכוליא שמאל בנפש. המליך אות ל' וקשר לו כתר וצר בו מאזנים בעולם ותשרי בשנה וכבד בנפש. המליך אות ע' וקשר לו כתר וצר בו גדי בעולם וטבת בשנה והמסס בנפש....";
  const anchor =
    'בספר יצירה פ"ה מ"י המליך אות ע\' ברוגז וקשר לו כתר וצרפן זה בזה וצר בהם גדי בעולם וטבת בשנה וכבד בנפש זו"נ';
  const spans = findQuotedSpans(excerpt, anchor, { citationMode: "direct_quote" });
  assert.ok(spans.length >= 1);
  for (let i = 1; i < spans.length; i++) {
    assert.ok(spans[i].start > spans[i - 1].end);
  }
  const hitTexts = spans.map((s) => excerpt.slice(s.start, s.end)).join(" ");
  assert.match(hitTexts, /המליך אות ע'/);
  // Must NOT jump backwards to an earlier planet's "וכבד בנפש"
  assert.ok(!hitTexts.includes("מאזנים"));
});

test("rejects false positives and trims trailing dangling prepositions/negations", () => {
  const ranEx =
    "שתי נרות מזרחיים דולקין מדשן את המזרחי ומניח את המערבי דולק שממנו מדליק את המנורה בין הערבים מצאו שכבה מדשנו ומדליקו ממזבח העולה, והילכך לעולם נר מערבי דולק להדליק ממנו האחרים כמו בין הערבים שהי' עושה בשעת הנס דמדאוריתא הוא שיהא נר אחד דולק תדיר בלא הפסק.";
  assert.deepEqual(
    findQuotedSpans(
      ranEx,
      'מדברי הר"ן שגם בנר המערבי בזמן עדות קבועה אלמלא כיבו אותו והטיבוהו מחדש הי\' דולק והולך לעולם',
      { citationMode: "paraphrase" }
    ),
    []
  );

  const rambamEx =
    "כָּל הָאוֹכֵל תְּרוּמָה אֲפִלּוּ פֵּרוֹת צָרִיךְ נְטִילַת יָדַיִם אַף עַל פִּי שֶׁהָיוּ יָדָיו טְהוֹרוֹת כְּמוֹ שֶׁיִּתְבָּאֵר בִּמְקוֹמוֹ. וְאֵינָהּ נֶאֱכֶלֶת עִם הַזָּר עַל הַשֻּׁלְחָן גְּזֵרָה שֶׁמָּא יֹאכַל מִמֶּנָּה. אֲבָל סָכִין אֶת הַקָּטָן בְּשֶׁמֶן תְּרוּמָה בְּתוֹךְ שִׁבְעָה.";
  assert.deepEqual(
    findQuotedSpans(rambamEx, 'הרמב"ם עפ"י הירושלמי', { citationMode: "paraphrase" }),
    []
  );

  const shabbatEx =
    "תָּנוּ רַבָּנַן: מִצְוַת חֲנוּכָּה נֵר אִישׁ וּבֵיתוֹ... אָמַר עוּלָּא: פְּלִיגִי בַּהּ תְּרֵי אָמוֹרָאֵי בְּמַעְרְבָא, חַד אָמַר טַעְמָא דְּבֵית שַׁמַּאי כְּנֶגֶד פָּרֵי הַחַג, וְטַעְמָא דְּבֵית הִלֵּל דְּמַעֲלִין בַּקֹּדֶשׁ וְאֵין";
  const shabbatSpans = findQuotedSpans(
    shabbatEx,
    "דטעמא דב\"ש כנגד פרי החג, וטעמא דב\"ה משום דמעלין בקודש ואין מורידין",
    { citationMode: "composite_quote" }
  );
  assert.ok(shabbatSpans.length >= 1);
  const lastHit = shabbatEx.slice(shabbatSpans.at(-1).start, shabbatSpans.at(-1).end);
  assert.ok(!/וְאֵין$/.test(lastHit), `Expected trailing וְאֵין to be trimmed, got: ${lastHit}`);
});

test("composes overlapping quote and diyuk marks cleanly without crossed tags", () => {
  const alHaNissim =
    "בחנוכה: בִּימֵי מַתִּתְיָֽהוּ בֶּן יוֹחָנָן כֹּהֵן גָּדוֹל חַשְׁמוֹנָאִי וּבָנָיו כְּשֶׁעָמְ֒דָה מַלְכוּת יָוָן הָרְ֒שָׁעָה עַל־עַמְּ֒ךָ יִשְׂרָאֵל לְהַשְׁכִּיחָם תּוֹרָתֶֽךָ וּלְהַעֲבִירָם מֵחֻקֵּי רְצוֹנֶֽךָ, וְאַתָּה בְּרַחֲמֶֽיךָ הָרַבִּים עָמַֽדְתָּ לָהֶם בְּעֵת צָרָתָם רַֽבְתָּ אֶת־רִיבָם דַּֽנְתָּ אֶת־דִּינָם נָקַֽמְתָּ אֶת־נִקְמָתָם מָסַֽרְתָּ גִבּוֹרִים בְּיַד חַלָּשִׁים";
  const html = highlightCitationExcerpt(alHaNissim, {
    anchorText: "ואתה עמדת להם בעת צרתם רבת את ריבם דנת את דינם נקמת את נקמתם",
    citationMode: "direct_quote",
    diyukPhrase: "רבת את ריבם",
  });
  assert.match(html, /<mark class="cit-quote-mark">.*<\/mark>/);
  assert.match(html, /<mark class="cit-quote-mark diyuk-mark">רַֽבְתָּ אֶת־רִיבָם<\/mark>/);
  // Zero nested <mark> tags
  assert.doesNotMatch(html, /<mark[^>]*>(?:(?!<\/mark>).)*<mark/);
  assert.equal(stripHtml(html), alHaNissim);
});

test("buildCenteredExcerptPreview centers a <= 200-char window around late quoted phrases", () => {
  const prefix =
    "דָּבָר אַחֵר, לֹא שָׁלַוְתִּי מִבָּבֶל וְלֹא שָׁקַטְתִּי מִמָּדַי וְלֹא נַחְתִּי מִיָּוָן, וַיָּבֹא רֹגֶז בֶּאֱדוֹם. וְכָתְבוּ הַמְּפָרְשִׁים בַּאֲרִיכוּת גְּדוֹלָה עַל עִנְיַן אַרְבַּע גָּלֻיּוֹת אֵלּוּ שֶׁעָבְרוּ עַל יִשְׂרָאֵל בְּמֶשֶׁךְ הַדּוֹרוֹת וְשֶׁכָּל גָּלוּת וְגָלוּת הָיָה לָהּ טַעַם פְּנִימִי מְיֻחָד. ";
  const quoted = "בּוֹאוּ וּנְפַזֵּר עַצְמֵנוּ בֵּין הָאֻמּוֹת";
  const suffix =
    " שֶׁכָּל זְמַן שֶׁאָנוּ מְכֻנָּסִין הַשְּׁטָר מָצוּי לְהִגָּבוֹת מֵעָלֵינוּ בְּפַעַם אַחַת וְכֵן הָיָה לָהֶם בְּעֶצֶם הַדָּבָר.";
  const excerpt = `${prefix}אָמַר לָהֶם יְהוּדָה: ${quoted},${suffix}`;
  assert.ok(excerpt.indexOf(quoted) > 260);

  const previewHtml = buildCenteredExcerptPreview(
    excerpt,
    {
      anchorText: "בואו ונפזר עצמנו בין האומות",
      citationMode: "direct_quote",
    },
    undefined,
    200
  );
  assert.match(previewHtml, /<mark class="cit-quote-mark">בּוֹאוּ וּנְפַזֵּר עַצְמֵנוּ בֵּין הָאֻמּוֹת<\/mark>/);
  const plain = stripHtml(previewHtml);
  assert.ok(plain.startsWith("…"));
  assert.ok(plain.length <= 205, `Preview too long: ${plain.length}`);
});

test("corpus smoke test: zero exceptions, 100% text fidelity, >=95% longer direct-quote recall, 0 short highlights", () => {
  const files = walkJsonFiles(path.resolve(import.meta.dirname, "../../data"));
  let totalCitations = 0;
  let eligibleLongDirect = 0;
  let matchedLongDirect = 0;
  let shortHighlighted = 0;

  for (const f of files) {
    const doc = JSON.parse(fs.readFileSync(f, "utf8"));
    if (!doc || !Array.isArray(doc.citations)) continue;
    const segs = Object.fromEntries((doc.segments || []).map((s) => [s.seg_index, s]));
    for (const cit of doc.citations) {
      const ex = (cit.canonical_excerpt_he || "").trim();
      if (!ex) continue;
      totalCitations++;
      const seg = segs[cit.seg_index];
      const anc = cit.source_anchor || {};
      const opts = {
        anchorText: anc.exact_text || "",
        segRasheiTevos: seg?.rashei_tevos || null,
        anchorStart: anc.char_start || 0,
        anchorEnd: anc.char_end || 0,
        citationMode: cit.citation_mode || "",
        diyukPhrase: cit.diyuk_check?.diyuk_phrase_he || "",
      };
      const spans = findQuotedSpans(ex, opts.anchorText, opts);
      const html = highlightCitationExcerpt(ex, opts);
      assert.equal(stripHtml(html), ex, `Text corrupted in ${doc.maamar_id} ${cit.citation_id}`);
      assert.doesNotMatch(html, /<mark[^>]*>(?:(?!<\/mark>).)*<mark/);

      const wordsEx = ex
        .replace(/\([^()]{1,65}\)/g, "")
        .split(/[\s\u05BE\u05C0\u05C3,.;:!?()\[\]{}—–\-/\\*]+/)
        .filter((w) => /[א-ת]/.test(w)).length;
      if (wordsEx < 12 && spans.length > 0) {
        shortHighlighted++;
      }
      if (
        (cit.citation_mode === "direct_quote" || cit.citation_mode === "composite_quote") &&
        wordsEx >= 12 &&
        (anc.exact_text || "").split(/\s+/).length / wordsEx <= 0.78
      ) {
        eligibleLongDirect++;
        if (spans.length > 0) matchedLongDirect++;
      }
    }
  }

  assert.ok(totalCitations > 2000);
  assert.equal(shortHighlighted, 0);
  const recall = matchedLongDirect / Math.max(1, eligibleLongDirect);
  assert.ok(
    recall >= 0.95,
    `Expected >=95% longer direct-quote recall, got ${(recall * 100).toFixed(1)}% (${matchedLongDirect}/${eligibleLongDirect})`
  );
});
