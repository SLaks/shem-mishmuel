import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildRawToPointedMap,
  clampNumber,
  commonPrefixLen,
  commonSuffixLen,
  countHebrewLetters,
  escapeRegExp,
  extractHebrewConsonants,
  foldFinalHebrewLetters,
  hasHebrewCombiningMarks,
  hebrewConsonantSkeleton,
  isHebrewCombiningMark,
  isHebrewCombiningMarkCode,
  isPlainRecord,
  isValidProcliticPrefix,
  normalizeHebrewQuotes,
  readRecordInt,
  readRecordString,
  readRecordStringOrNumber,
  stripHebrewDiacritics,
  stripNikud,
} from "../../web/hebrew-text.ts";
import {
  fallbackSearchLinksForCit,
  findSubSegForCitation,
  mergeCitationCollectiveWitnesses,
} from "../../web/src/reader/slipHelpers.ts";
import { createExternalStore } from "../../web/src/state/createExternalStore.ts";
import type { Citation, CollectiveMotif } from "../../web/src/types/corpus.ts";
import {
  getCitationSealStatus,
  intToGematria,
  intToGematriaLetters,
} from "../../web/ui-helpers.ts";
import { SAMPLE_MAAMAR } from "./fixtures/sampleMaamar.ts";

describe("web/hebrew-text.ts SSOT primitives", () => {
  it("distinguishes 1:1 offset-preserving stripNikud from NFKC/ZW-stripping stripHebrewDiacritics", () => {
    // Presentation form U+FB4F ('ﭏ') + ZWSP + pointed Hebrew + Masoretic maqaf & sof pasuq
    const sample = "\uFB4F\u200Bהִים־יְהִי־אוֹר׃";
    const nikudStripped = stripNikud(sample);
    const diacriticsStripped = stripHebrewDiacritics(sample);

    // stripNikud keeps U+FB4F as 1 UTF-16 code unit and preserves ZWSP + maqaf + sof pasuq
    assert.equal(nikudStripped, "\uFB4F\u200Bהים־יהי־אור׃");

    // stripHebrewDiacritics decomposes U+FB4F -> "אל" via NFKC and removes ZWSP while keeping maqaf & sof pasuq
    assert.equal(diacriticsStripped, "אלהים־יהי־אור׃");
  });

  it("excludes Masoretic structural separators (0x05BE, 0x05C0, 0x05C3, 0x05C6) from combining marks", () => {
    for (const separator of [0x05be, 0x05c0, 0x05c3, 0x05c6]) {
      assert.equal(isHebrewCombiningMarkCode(separator), false);
      assert.equal(isHebrewCombiningMark(String.fromCharCode(separator)), false);
      assert.equal(hasHebrewCombiningMarks(String.fromCharCode(separator)), false);
    }
    for (const mark of [0x0591, 0x05b0, 0x05b8, 0x05bc, 0x05bd, 0x05bf, 0x05c1, 0x05c2, 0x05c4, 0x05c5, 0x05c7]) {
      assert.equal(isHebrewCombiningMarkCode(mark), true);
      assert.equal(isHebrewCombiningMark(String.fromCharCode(mark)), true);
      assert.equal(hasHebrewCombiningMarks(`א${String.fromCharCode(mark)}`), true);
    }
  });

  it("aligns raw consonant offsets to vocalized offsets and supports consonantal helpers", () => {
    const raw = "ויאמר־לו";
    const pointed = "וַיֹּאמֶר־לוֹ";
    const map = buildRawToPointedMap(raw, pointed);
    assert.equal(map.length, raw.length + 1);
    assert.equal(pointed.slice(map[0], map[5]), "וַיֹּאמֶר");
    assert.equal(pointed.slice(map[5], map[6]), "־");
    assert.equal(pointed.slice(map[6], map[raw.length]), "לוֹ");

    assert.equal(normalizeHebrewQuotes("רש״י ז׳׳ל ור׳ יוחנן"), 'רש"י ז"ל ור\' יוחנן');
    assert.equal(foldFinalHebrewLetters("מלך העולם מציון"), "מלכ העולמ מציונ");
    assert.equal(isValidProcliticPrefix("וכש"), true);
    assert.equal(isValidProcliticPrefix("אב"), false);
    assert.equal(countHebrewLetters("בְּרֵאשִׁית!"), 6);
    assert.equal(extractHebrewConsonants("\uFB4Fהִים 123"), "אלהים");
    assert.equal(hebrewConsonantSkeleton("החושך"), "החשכ");
    assert.equal(hebrewConsonantSkeleton("החושך", { foldFinals: false }), "החשך");
    assert.equal(commonPrefixLen("בראשית ברא", "בראשית רבה"), 7);
    assert.equal(commonSuffixLen("שבת שלום", "אור שלום"), 5);
    assert.equal(escapeRegExp("a.b*c?[d]"), "a\\.b\\*c\\?\\[d\\]");
    assert.equal(clampNumber(15, 0, 10), 10);
  });

  it("narrows plain records and reads typed scalar properties safely", () => {
    assert.equal(isPlainRecord({ a: 1 }), true);
    assert.equal(isPlainRecord(null), false);
    assert.equal(isPlainRecord([1, 2]), false);
    assert.equal(isPlainRecord("str"), false);

    const rec: Record<string, unknown> = {
      empty: "   ",
      title: "  שם משמואל  ",
      year: 5671.9,
      countStr: " 42 ",
    };
    assert.equal(readRecordString(rec, ["missing", "empty", "title"]), "שם משמואל");
    assert.equal(readRecordInt(rec, ["missing", "year"]), 5671);
    assert.equal(readRecordStringOrNumber(rec, ["year"]), "5671.9");
    assert.equal(readRecordStringOrNumber(rec, ["countStr"]), "42");
  });
});

describe("web/ui-helpers.ts gematria & seal status SSOT", () => {
  it("keeps intToGematria safe for Array.prototype.map while intToGematriaLetters omits geresh/gershayim", () => {
    assert.deepEqual([1, 15, 16, 115].map(intToGematria), ["א׳", "ט״ו", "ט״ז", "קט״ו"]);
    assert.deepEqual([1, 15, 16, 115].map(intToGematriaLetters), ["א", "טו", "טז", "קטו"]);

    assert.equal(getCitationSealStatus(null), "unconfirmed");
    assert.equal(
      getCitationSealStatus({ source_text_available: false, canonical_excerpt_he: "" }),
      "unavailable",
    );
    assert.equal(
      getCitationSealStatus({
        canonical_excerpt_he: "בראשית ברא",
        verification: { status: "unconfirmed" },
      }),
      "unconfirmed",
    );
    assert.equal(
      getCitationSealStatus({
        canonical_excerpt_he: "בראשית ברא",
        verification: { status: "verified", method: "blind_agent" },
      }),
      "blind",
    );
    assert.equal(
      getCitationSealStatus({
        canonical_excerpt_he: "בראשית ברא",
        verification: { status: "verified", method: "deterministic_ngram" },
      }),
      "deterministic",
    );
  });
});

describe("web/src/state/createExternalStore.ts SSOT", () => {
  it("notifies subscribers only when setSnapshot or patchSnapshot changes values under Object.is", () => {
    const store = createExternalStore({ count: 1, label: "init" });
    let notifications = 0;
    const unsub = store.subscribe(() => {
      notifications++;
    });

    assert.equal(store.patchSnapshot({ count: 1 }), false);
    assert.equal(notifications, 0);

    assert.equal(store.patchSnapshot({ count: 2 }), true);
    assert.equal(notifications, 1);
    assert.deepEqual(store.getSnapshot(), { count: 2, label: "init" });

    const snap = store.getSnapshot();
    store.setSnapshot(snap);
    assert.equal(notifications, 1);

    unsub();
    store.patchSnapshot({ label: "after-unsub" });
    assert.equal(notifications, 1);
  });
});

describe("web/src/reader/slipHelpers.ts shared citation helpers", () => {
  it("builds fallback search links, resolves sub-segments, and merges collective witnesses", () => {
    const baseCit = SAMPLE_MAAMAR.citations?.[0];
    assert.ok(baseCit !== undefined);

    const links = fallbackSearchLinksForCit(baseCit);
    assert.equal(links.length, 3);
    assert.deepEqual(
      links.map((l) => l.provider),
      ["sefaria", "wikisource_he", "web_search"],
    );
    assert.deepEqual(
      fallbackSearchLinksForCit({ ...baseCit, display_ref_he: "   " }),
      [],
    );

    const segWithSubs = SAMPLE_MAAMAR.segments.find(
      (s) => (s.editorial?.sub_segments?.length ?? 0) >= 2,
    );
    if (segWithSubs !== undefined) {
      const sub2 = segWithSubs.editorial?.sub_segments?.[1];
      assert.ok(sub2 !== undefined);
      const syntheticCit: Citation = {
        ...baseCit,
        seg_index: segWithSubs.seg_index,
        source_anchor: {
          char_start: sub2.raw_start,
          char_end: Math.min(sub2.raw_end, sub2.raw_start + 4),
          exact_text: "בדיקה",
        },
      };
      assert.equal(findSubSegForCitation(SAMPLE_MAAMAR, syntheticCit, true), sub2.sub_index);
      assert.equal(findSubSegForCitation(SAMPLE_MAAMAR, syntheticCit, false), null);
    }

    const citWithCollective: Citation = {
      ...baseCit,
      collective_witnesses: [
        {
          sefaria_ref: "Shabbat 88a:5",
          display_ref_he: "שבת פ״ח א",
          work_he: "תלמוד בבלי",
          canonical_excerpt_he: "",
        },
      ],
    };
    const motif: CollectiveMotif = {
      motif_id: "test-motif",
      title_he: "כפה עליהם הר כגיגית",
      witnesses: [
        {
          sefaria_ref: "Shabbat 88a:5",
          display_ref_he: "שבת פ״ח א",
          work_he: "תלמוד בבלי",
          canonical_excerpt_he: "מלמד שכפה הקב״ה עליהם את ההר כגיגית",
          quote_spans: [[6, 20]],
        },
      ],
      occurrences: [],
    };
    const merged = mergeCitationCollectiveWitnesses(citWithCollective, motif);
    assert.equal(merged.length, 1);
    const firstMerged = merged[0];
    assert.ok(firstMerged !== undefined);
    assert.equal(firstMerged.canonical_excerpt_he, "מלמד שכפה הקב״ה עליהם את ההר כגיגית");
    assert.deepEqual(firstMerged.quote_spans, [[6, 20]]);
  });
});
