import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  coreHebrewStem,
  diffCitationDiyuk,
  diffQuoteAgainstSource,
  hebrewConsonantSkeleton,
  isValidProcliticPrefix,
  normalizeHebrewSearchConsonants,
  stripHebrewDiacritics,
} from "../../web/src/lib/diyukDiff.ts";
import type { Citation } from "../../web/src/types/corpus.ts";

describe("diyukDiff Hebrew normalization (smlib.hebrew_norm parity)", () => {
  it("preserves maqaf (U+05BE), paseq, and sof-pasuq when stripping diacritics, and splits maqaf for search", () => {
    const pointed = "וַיֹּאמֶר־לוֹ אֱלֹקִים יְהִי־אוֹר׃";
    assert.equal(stripHebrewDiacritics(pointed), "ויאמר־לו אלקים יהי־אור׃");
    assert.equal(
      normalizeHebrewSearchConsonants(pointed, { foldFinals: true }),
      "ויאמר לו אלהימ יהי אור",
    );
  });

  it("validates 1-3 letter proclitic prefixes and rejects invalid clusters", () => {
    for (const valid of ["", "ב", "וה", "וב", "מה", "לכ", "לכש", "ומה", "שבה", "דלה"]) {
      assert.equal(isValidProcliticPrefix(valid), true, `Expected valid proclitic: ${valid}`);
    }
    for (const invalid of ["א", "ת", "במ", "שש", "ובמה", "קצ"]) {
      assert.equal(isValidProcliticPrefix(invalid), false, `Expected invalid proclitic: ${invalid}`);
    }
  });

  it("normalizes ktiv malei/chaser skeletons and extracts core stems", () => {
    assert.equal(hebrewConsonantSkeleton("שמיים"), hebrewConsonantSkeleton("שמים"));
    assert.equal(hebrewConsonantSkeleton("לפוטרן"), hebrewConsonantSkeleton("לפטרן"));
    assert.equal(coreHebrewStem("ובהתכללותם"), "כלל");
  });
});

describe("Token-LCS Diyuk Quote-vs-Source Word Diff", () => {
  it("aligns maqaf-joined, vocalized, Divine-Name, proclitic, and ktiv-malei variants with bidirectional partner indices", () => {
    const quote = "דכתיב ויכלו השמיים והארץ וגו' וישבות ה' ביום השביעי";
    const source = "וַיְכֻלּוּ הַשָּׁמַיִם וְהָאָרֶץ וְכָל־צְבָאָם וַיִּשְׁבֹּת אֱלֹהִים בַּיּוֹם הַשְּׁבִיעִי";

    const diff = diffQuoteAgainstSource(quote, source);

    // Every shared token has a strict bidirectional partner tether
    for (const qt of diff.quoteTokens) {
      if (qt.kind === "shared") {
        const pIdx = qt.partnerIndex;
        assert.ok(pIdx !== null);
        const partner = diff.sourceTokens[pIdx];
        assert.ok(partner, "partner source token must exist");
        assert.equal(partner.kind, "shared");
        assert.equal(partner.partnerIndex, qt.index);
      } else {
        assert.equal(qt.partnerIndex, null);
      }
    }
    for (const st of diff.sourceTokens) {
      if (st.kind === "shared") {
        const pIdx = st.partnerIndex;
        assert.ok(pIdx !== null);
        const partner = diff.quoteTokens[pIdx];
        assert.ok(partner);
        assert.equal(partner.partnerIndex, st.index);
      } else {
        assert.equal(st.partnerIndex, null);
      }
    }

    // "דכתיב" and "ה'" are author_added (since source has "אלהים", not "יהוה"), "וגו'" is flagged as ellipsis
    const addedSurfaces = diff.quoteTokens
      .filter((t) => t.kind === "author_added" && !t.isEllipsis)
      .map((t) => t.surface);
    assert.deepEqual(addedSurfaces, ["דכתיב", "ה'"]);

    const ellipsisTokens = diff.quoteTokens.filter((t) => t.isEllipsis);
    assert.equal(ellipsisTokens.length, 1);
    assert.equal(ellipsisTokens[0]?.surface, "וגו'");

    // "וְכָל", "צְבָאָם", and "אֱלֹהִים" (maqaf-split!) are marked source_omitted
    const omittedNorms = diff.sourceTokens
      .filter((t) => t.kind === "source_omitted")
      .map((t) => t.normalized);
    assert.deepEqual(omittedNorms, ["וכל", "צבאמ", "אלהימ"]);

    // "השמיים" <-> "הַשָּׁמַיִם" and "וישבות" <-> "וַיִּשְׁבֹּת" matched via orthographic tier
    const shamayimTok = diff.quoteTokens.find((t) => t.surface === "השמיים");
    assert.ok(shamayimTok);
    assert.equal(shamayimTok.kind, "shared");
    assert.equal(shamayimTok.matchTier, "orthographic");
  });

  it("matches proclitic shifts (e.g. דשבת vs השבת) and detects verbatim quotes", () => {
    const procliticDiff = diffQuoteAgainstSource("דשבת מאחד את הבריאה", "השבת מאחד את הבריאה");
    assert.equal(procliticDiff.summary.sharedCount, 4);
    assert.equal(procliticDiff.quoteTokens[0]?.matchTier, "proclitic");
    assert.equal(procliticDiff.summary.variantClass, "orthographic_or_proclitic");

    const verbatim = diffQuoteAgainstSource("אין סומא מוליד סומא", "אֵין סוּמָא מוֹלִיד סוּמָא");
    assert.equal(verbatim.summary.variantClass, "verbatim");
    assert.equal(verbatim.summary.similarity, 1);
  });

  it("windows long canonical_excerpt_he via quote_spans in diffCitationDiyuk", () => {
    const prefixNoise = "פתיחה ארוכה מאוד בסוגיא שאינה קשורה לציטוט כלל וכלל. ";
    const coreClause = "אין דעתם של בני אדם שוות זה לזה";
    const suffixNoise = " והמשך הגמרא שם בענין ברכת החכם הרזים על אוכלוסי ישראל.";
    const fullExcerpt = prefixNoise + coreClause + suffixNoise;
    const spanStart = prefixNoise.length;
    const spanEnd = spanStart + coreClause.length;

    const cit: Citation = {
      citation_id: "cit-berakhot",
      seg_index: 2,
      sefaria_ref: "Berakhot 58a:11",
      source_anchor: {
        char_start: 10,
        char_end: 35,
        exact_text: "אין דעתם של בני אדם שוות",
      },
      canonical_excerpt_he: fullExcerpt,
      quote_spans: [[spanStart, spanEnd]],
    };

    const res = diffCitationDiyuk(cit);
    assert.ok(res !== null);
    assert.equal(res.summary.sharedCount, 6);
    assert.equal(res.summary.authorAddedCount, 0);
    // Surrounding unquoted sentences were cleanly excluded by quote_spans windowing
    assert.equal(res.summary.sourceOmittedCount, 2); // only "זה לזה" inside the span
  });
});
