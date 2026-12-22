import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  expandQueryTerms,
  findFullTextMatch,
  matchesQuery,
  normSearchHebrew,
  scoreQueryMatch,
  skeletonVavYod,
  stripDiacriticsOnly,
  tokenizeClientQuery,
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
      matchesQuery(["זאת חנוכה וסוד השמיני", "סגולת היום השמיני בחנוכה", "הארת היום השמיני"], "היום השמיני", {
        domain: "topic",
      }),
    );
    assert.ok(matchesQuery(["תרבות יוון והתייוונות"], "חכמת יוון", { domain: "topic" }));
  });

  it("matches Aramaic/Hebrew equivalents and Divine Name variants in Full-Text Search with valid offsets", () => {
    const text = "וְאָמְרוּ בַּזֹּהַר הַקָּדוֹשׁ דְּאוֹרַיְיתָא וְקוּדְשָׁא בְּרִיךְ הוּא כֹּלָּא חַד, כְּמוֹ שֶׁכָּתוּב וְגוֹ׳.";
    const hit1 = findFullTextMatch(text, 'בזוה"ק');
    assert.ok(hit1 !== null);
    assert.ok(hit1.matchEnd > hit1.matchStart);
    assert.match(stripDiacriticsOnly(text.slice(hit1.matchStart, hit1.matchEnd)), /זהר|זוהר/);

    const olamHazeh = "נֶאֱמַר לְעוֹלָם הַזֶּה בְּהֶעְלֵם";
    const hit2 = findFullTextMatch(olamHazeh, 'לעוה"ז');
    assert.ok(hit2 !== null);
    assert.ok(stripDiacriticsOnly(olamHazeh.slice(hit2.matchStart, hit2.matchEnd)).includes("עולם"));

    const hitDiv = findFullTextMatch("שֶׁשֵּׁם ה׳ נִקְרָא עָלָיו בְּפֵרוּשׁ אֱלֹקִים", "שם יהוה אלהים");
    assert.ok(hitDiv !== null);
    assert.ok(hitDiv.score >= 0.7);
  });

  it("keeps short 2-letter acronyms boundary-safe and returns null on non-matches", () => {
    assert.equal(findFullTextMatch("טקסט קצר בלי קשר לשאילתה", "מאדים ונוגה"), null);
    assert.equal(matchesQuery(['פרק י"ז'], 'ב"ח', { domain: "sefer" }), false);
  });
});

describe("web/search-matcher corner cases", () => {
  it("treats empty / whitespace queries as match-all and empty haystacks as no-match", () => {
    assert.equal(matchesQuery(["anything"], ""), true);
    assert.equal(matchesQuery(["anything"], "   "), true);
    assert.equal(matchesQuery([], "שבת"), false);
    assert.equal(matchesQuery(["", null, undefined], "שבת"), false);
  });

  it("accepts a single string field and matches case-insensitively in English", () => {
    assert.equal(matchesQuery("Talmud Bavli, Shabbos 21b", "shabbos"), true);
    assert.equal(matchesQuery("Talmud Bavli", "YERUSHALMI"), false);
  });

  it("matches across fields, ignoring nikud, maqaf, HTML tags, and final-letter forms", () => {
    assert.equal(matchesQuery(["<b>וְהִנֵּה</b>", "עַל־כֵּן"], "על כן"), true);
    assert.equal(matchesQuery(["שלום עליכם"], "שלומ"), true);
    assert.equal(normSearchHebrew("<i>שָׁלוֹם</i>&nbsp;עוֹלָם"), "שלום עולם");
  });

  it("normalizes gershayim / geresh punctuation to ASCII quotes before matching", () => {
    assert.equal(matchesQuery(['מהר"ל'], "מהר״ל", { domain: "sefer" }), true);
    assert.equal(normSearchHebrew("ר׳ יהודה", { expandAbbr: false }), "ר יהודה");
  });

  it("stripDiacriticsOnly and normSearchHebrew coerce nullish input to empty strings", () => {
    assert.equal(stripDiacriticsOnly(null), "");
    assert.equal(normSearchHebrew(undefined as unknown as string), "");
    assert.equal(skeletonVavYod(""), "");
  });

  it("findFullTextMatch rejects too-short queries and empty sources", () => {
    assert.equal(findFullTextMatch("", "שבת"), null);
    assert.equal(findFullTextMatch("שבת קודש", "ש"), null);
    assert.equal(findFullTextMatch("שבת קודש", "  ש  "), null);
    assert.equal(findFullTextMatch("...", "שבת"), null);
  });

  it("returns an exact-phrase hit with score 1 whose raw span extends over trailing nikud", () => {
    const text = "וּבְיוֹם הַשַּׁבָּת קֹדֶשׁ";
    const hit = findFullTextMatch(text, "השבת");
    assert.ok(hit);
    assert.equal(hit.score, 1);
    const span = text.slice(hit.matchStart, hit.matchEnd);
    assert.equal(stripDiacriticsOnly(span), "השבת");
    assert.equal(span, "הַשַּׁבָּת", "span keeps the final letter's vowel marks");
  });

  it("returns valid in-bounds offsets for every hit and prefers a tight multi-word window", () => {
    const text = "אור גדול מאד ויש חושך גדול. ואחר כך אור וחושך יחדיו בעולם הזה";
    const hit = findFullTextMatch(text, "אור חושך");
    assert.ok(hit);
    assert.ok(hit.matchStart >= 0 && hit.matchEnd <= text.length && hit.matchEnd > hit.matchStart);
    assert.ok(hit.score >= 0.7 && hit.score <= 1);
  });

  it("never returns a span outside the source for adversarial inputs", () => {
    const inputs = ['""""', "״״״ ׳׳׳", "־־־ ׃׃", "a".repeat(5000), "בְּ".repeat(500)];
    for (const src of inputs) {
      for (const q of ["aa", "בב", 'ב"ב', "zz zz"]) {
        const hit = findFullTextMatch(src, q);
        if (hit) {
          assert.ok(hit.matchStart >= 0 && hit.matchEnd <= src.length && hit.matchStart < hit.matchEnd, `${q} in ${src.slice(0, 10)}`);
        }
      }
    }
  });

  it("expandQueryTerms is total and deterministic for empty and repeated queries", () => {
    const empty = expandQueryTerms("");
    assert.equal(empty.normPhrase, "");
    assert.deepEqual(empty.tokenGroups, []);
    assert.deepEqual(expandQueryTerms('זוה"ק', { domain: "sefer" }), expandQueryTerms('זוה"ק', { domain: "sefer" }));
  });

  it("scopes Sefer-alias expansion to Sefer-like domains", () => {
    const sefer = expandQueryTerms("משנה תורה", { domain: "sefer" });
    const topic = expandQueryTerms("משנה תורה", { domain: "topic" });
    assert.ok(sefer.altPhrases.length > topic.altPhrases.length);
  });

  it("tokenizeClientQuery preserves acronym identity alongside expanded forms and scoreQueryMatch boosts primary titles", () => {
    const toks = tokenizeClientQuery('רש"י בש"ס');
    assert.equal(toks.length, 2);
    const [t0, t1] = toks;
    assert.ok(t0 && t1);
    assert.equal(t0.is_acronym, true);
    assert.equal(t0.cons, "רשי");
    assert.equal(t0.expanded_cons, "");
    assert.equal(t1.is_acronym, true);
    assert.equal(t1.cons, "בשס");
    assert.ok(t1.expanded_cons.length > 3);

    const exactRashiBook = scoreQueryMatch(
      ['רש"י על בראשית', 'רש"י על בראשית ל״ז:א׳', "Rashi on Genesis 37:1:1", "פירוש רש״י"],
      'רש"י',
      { domain: "sefer" },
    );
    const incidentalBodyMention = scoreQueryMatch(
      ["תלמוד בבלי — שבת", "שבת כ״א ע״ב", "Shabbat 21b:2", "כמו שפירש רבי שלמה יצחקי בסוגיא"],
      'רש"י',
      { domain: "sefer" },
    );
    assert.ok(exactRashiBook > incidentalBodyMention);
  });

  it("findFullTextMatch enforces word/proclitic boundaries on short <=3-char queries", () => {
    // "נר" must NOT false-match inside "נראה", while still matching standalone "נר" or proclitic "ובנר"
    assert.equal(findFullTextMatch("נראה לעין כל אדם", "נר"), null);
    const procliticHit = findFullTextMatch("נראה כי ובנר מצוה ותורה אור", "נר");
    assert.ok(procliticHit !== null);
    assert.equal( "נראה כי ובנר מצוה ותורה אור".slice(procliticHit.matchStart, procliticHit.matchEnd), "ובנר");
  });
});
