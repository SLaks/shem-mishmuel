import assert from "node:assert/strict";
import { test } from "node:test";
import { extractRelevantSnippet } from "../../web/src/reader/slipHelpers.ts";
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
