import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  classifyFrequencyBucket,
  classifyIdfRarityBucket,
  classifyMashalFamily,
  classifyPrimerFrequencyBucket,
  dominantValue,
  extractBookPrefix,
  extractHebrewInitial,
  inferEraBandId,
  resolveSourceTierBucket,
  shouldHideSingleMatchedHeader,
  sortItemsByMode,
} from "../../web/src/components/views/topicsGroupingHelpers.ts";

describe("topicsGroupingHelpers", () => {
  it("hides single collapsible header only when single section heading matches active filter label", () => {
    assert.equal(shouldHideSingleMatchedHeader(1, "קבלה", "קבלה"), true);
    assert.equal(shouldHideSingleMatchedHeader(1, " קבלה ", "קבלה"), true);
    assert.equal(shouldHideSingleMatchedHeader(1, "קבלה", "חסידות"), false);
    assert.equal(shouldHideSingleMatchedHeader(2, "קבלה", "קבלה"), false);
    assert.equal(shouldHideSingleMatchedHeader(1, null, "קבלה"), false);
  });

  it("classifies mashal families and frequency/rarity buckets deterministically", () => {
    assert.equal(classifyMashalFamily("light_vessel"), "nature_light");
    assert.equal(classifyMashalFamily("king_son"), "royal_society");
    assert.equal(classifyMashalFamily("artisan_smith"), "craft_body");
    assert.equal(classifyMashalFamily("unknown_key"), "general");

    assert.equal(classifyFrequencyBucket(1), "single");
    assert.equal(classifyFrequencyBucket(3), "medium");
    assert.equal(classifyFrequencyBucket(5), "high");

    assert.equal(classifyPrimerFrequencyBucket(2), "low");
    assert.equal(classifyPrimerFrequencyBucket(9), "medium");
    assert.equal(classifyPrimerFrequencyBucket(20), "high");

    assert.equal(classifyIdfRarityBucket(7.2), "ultra");
    assert.equal(classifyIdfRarityBucket(6.3), "high");
    assert.equal(classifyIdfRarityBucket(5.1), "moderate");
  });

  it("extracts book prefixes, Hebrew initials, era bands, and dominant values", () => {
    assert.equal(extractBookPrefix("Genesis 37:1"), "Genesis");
    assert.equal(extractBookPrefix("Zohar, Bereshit 12a"), "Zohar");
    assert.equal(extractBookPrefix("Shabbat 21b:10"), "Shabbat");
    assert.equal(extractHebrewInitial("שְׁמִירַת הַבְּרִית"), "ש");
    assert.equal(extractHebrewInitial("\"אמונה\""), "א");
    assert.equal(inferEraBandId(5671), "pre_wwi_sochatchov");
    assert.equal(inferEraBandId(5676), "wwi_refugee_lodz");
    assert.equal(inferEraBandId(5680), "post_wwi_poland_otwock");
    assert.equal(dominantValue(["vayeshev", "chanukah", "chanukah"], "other"), "chanukah");
    assert.equal(dominantValue([], "other"), "other");
  });

  it("resolves liturgy references to tier 4 and sorts items by mode", () => {
    assert.equal(resolveSourceTierBucket("Siddur Ashkenaz, Al HaNissim", "על הניסים"), 4);
    assert.equal(resolveSourceTierBucket("Genesis 1:1", "בראשית א:א"), 1);

    const items = [
      { id: "a", count: 2, label: "תורה", year: 5680 },
      { id: "b", count: 5, label: "אמונה", year: 5671 },
      { id: "c", count: 1, label: "שבת", year: 5676 },
    ];
    assert.deepEqual(
      sortItemsByMode(items, "count", { getCount: (x) => x.count }).map((x) => x.id),
      ["b", "a", "c"],
    );
    assert.deepEqual(
      sortItemsByMode(items, "alpha", { getLabel: (x) => x.label }).map((x) => x.id),
      ["b", "c", "a"],
    );
    assert.deepEqual(
      sortItemsByMode(items, "chrono", { getYear: (x) => x.year }).map((x) => x.id),
      ["b", "c", "a"],
    );
  });
});
