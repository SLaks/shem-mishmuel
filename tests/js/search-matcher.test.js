import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  stripDiacriticsOnly,
  normSearchHebrew,
  skeletonVavYod,
  expandQueryTerms,
  matchesQuery,
  findFullTextMatch,
} from "../../web/search-matcher.js";

describe("web/search-matcher unified Sefer, Topic, and Citation matching", () => {
  it("strips nikud while preserving maqaf for display and converting maqaf to spaces for search", () => {
    const raw = "וְהִנֵּה־עַל־כֵּן נֶאֱמַר";
    assert.equal(stripDiacriticsOnly(raw), "והנה־על־כן נאמר");
    assert.equal(normSearchHebrew(raw), "והנה על כן נאמר");
  });

  it("folds final letters and handles plene/defective vav/yod spelling", () => {
    assert.equal(skeletonVavYod("גאולה ושמיים"), skeletonVavYod("גאלה ושמים"));
    assert.ok(matchesQuery(["דקדוק בסגנון הצדיקים"], "צדיקם", { domain: "topic" }));
    assert.ok(matchesQuery(["אחדות המוח והלב"], "מוח ולב", { domain: "topic" }));
  });

  it("expands Sefer aliases and Rabbinic acronyms bidirectionally", () => {
    assert.ok(matchesQuery(["זוהר הקדוש, בראשית א׳:ב׳"], 'זוה"ק', { domain: "sefer" }));
    assert.ok(matchesQuery(['הרמב"ם, הלכות תשובה ט׳:א׳'], "משנה תורה", { domain: "sefer" }));
    assert.ok(matchesQuery(["תלמוד בבלי, שבת כ״א ע״ב"], 'ש"ס שבת', { domain: "sefer" }));
    assert.ok(matchesQuery(['בית חדש (ב"ח), אורח חיים תר"ע'], "בית חדש", { domain: "sefer" }));
  });

  it("expands Topic synonyms and searches across aliases_he", () => {
    const qExp = expandQueryTerms("מסירות נפש", { domain: "topic" });
    assert.ok(qExp.altPhrases.length >= 1);
    assert.ok(
      matchesQuery(
        ["זאת חנוכה וסוד השמיני", "סגולת היום השמיני בחנוכה", "הארת היום השמיני"],
        "היום השמיני",
        { domain: "topic" }
      )
    );
    assert.ok(
      matchesQuery(["תרבות יוון והתייוונות"], "חכמת יוון", { domain: "topic" })
    );
  });

  it("matches Aramaic/Hebrew equivalents and Divine Name variants in Full-Text Search with valid offsets", () => {
    const text = "וְאָמְרוּ בַּזֹּהַר הַקָּדוֹשׁ דְּאוֹרַיְיתָא וְקוּדְשָׁא בְּרִיךְ הוּא כֹּלָּא חַד, כְּמוֹ שֶׁכָּתוּב וְגוֹ׳.";
    const hit1 = findFullTextMatch(text, 'בזוה"ק');
    assert.ok(hit1 !== null);
    assert.ok(hit1.matchEnd > hit1.matchStart);
    assert.match(stripDiacriticsOnly(text.slice(hit1.matchStart, hit1.matchEnd)), /זהר|זוהר/);

    const hit2 = findFullTextMatch("נֶאֱמַר לְעוֹלָם הַזֶּה בְּהֶעְלֵם", 'לעוה"ז');
    assert.ok(hit2 !== null);
    assert.ok(stripDiacriticsOnly("נֶאֱמַר לְעוֹלָם הַזֶּה בְּהֶעְלֵם".slice(hit2.matchStart, hit2.matchEnd)).includes("עולם"));

    const hitDiv = findFullTextMatch("שֶׁשֵּׁם ה׳ נִקְרָא עָלָיו בְּפֵרוּשׁ אֱלֹקִים", "שם יהוה אלהים");
    assert.ok(hitDiv !== null);
    assert.ok(hitDiv.score >= 0.7);
  });

  it("keeps short 2-letter acronyms boundary-safe and returns null on non-matches", () => {
    assert.equal(findFullTextMatch("טקסט קצר בלי קשר לשאילתה", "מאדים ונוגה"), null);
    assert.equal(matchesQuery(["פרק י\"ז"], 'ב"ח', { domain: "sefer" }), false);
  });
});
