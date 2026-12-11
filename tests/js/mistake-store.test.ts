import assert from "node:assert/strict";
import { test } from "node:test";

import {
  addMistake,
  clearMistakes,
  exportMistakesJson,
  formatMistakesForPrompt,
  getMistakeCategoryLabel,
  getMistakeCount,
  getMistakes,
  getSegmentMistakeCount,
  importMistakesJson,
  MISTAKE_CATEGORIES,
  removeMistake,
  updateMistake,
} from "../../web/mistake-store.js";
import type { MistakesExport, MistakeStorage } from "../../web/mistake-store.js";

/** In-memory `localStorage` stand-in so the store can be exercised without a DOM. */
class MemoryStorage implements MistakeStorage {
  readonly #items = new Map<string, string>();

  getItem(key: string): string | null {
    return this.#items.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.#items.set(key, value);
  }
}

test("MISTAKE_CATEGORIES and labels expose Hebrew and English metadata", () => {
  assert.equal(MISTAKE_CATEGORIES.length, 8);
  assert.equal(getMistakeCategoryLabel("nikud", "he"), "ניקוד");
  assert.equal(getMistakeCategoryLabel("nikud", "en"), "Nikud (Vocalization)");
  assert.equal(getMistakeCategoryLabel("nonexistent", "en"), "UI / Other");
});

test("addMistake, getMistakes, getSegmentMistakeCount, updateMistake, removeMistake, clearMistakes", () => {
  const storage = new MemoryStorage();
  assert.equal(getMistakeCount(storage), 0);
  assert.deepEqual(getMistakes(storage), []);

  const rec1 = addMistake(
    {
      category: "nikud",
      selectedText: "  שַׁלְוָה  ",
      context: "", // optional context
      location: {
        view: "reader",
        urlPath: "/maamar/vayeshev-5671-01/2",
        maamarId: "vayeshev-5671-01",
        maamarHeaderHe: "פרשת וישב תרע״א",
        segIndex: 2,
        targetType: "selection",
      },
    },
    storage,
  );

  assert.ok(rec1.id.startsWith("err-"));
  assert.equal(rec1.category, "nikud");
  assert.equal(rec1.selectedText, "שַׁלְוָה");
  assert.equal(rec1.context, "");
  assert.equal(rec1.location.segIndex, 2);

  const rec2 = addMistake(
    {
      category: "bogus_category",
      context: "Button label clipped",
      location: { view: "topics", urlPath: "/topics" },
    },
    storage,
  );
  assert.equal(rec2.category, "other");
  assert.equal(rec2.location.maamarId, null);
  assert.equal(rec2.location.segIndex, null);

  assert.equal(getMistakeCount(storage), 2);
  assert.equal(getSegmentMistakeCount("vayeshev-5671-01", 2, storage), 1);
  assert.equal(getSegmentMistakeCount("vayeshev-5671-01", 3, storage), 0);

  // Newest first
  assert.equal(getMistakes(storage)[0]?.id, rec2.id);

  // Update
  const updated = updateMistake(
    rec1.id,
    { category: "typo", selectedText: "שֶׁלָּוָה", context: "Should be שֶׁלָּוָה" },
    storage,
  );
  assert.ok(updated !== null, "expected an existing record to be updated");
  assert.equal(updated.category, "typo");
  assert.equal(updated.selectedText, "שֶׁלָּוָה");
  assert.equal(updated.context, "Should be שֶׁלָּוָה");
  assert.equal(updateMistake("missing-id", { context: "x" }, storage), null);

  // Remove one
  const remaining = removeMistake(rec2.id, storage);
  assert.equal(remaining.length, 1);
  assert.equal(remaining[0]?.id, rec1.id);

  // Clear all
  clearMistakes(storage);
  assert.equal(getMistakeCount(storage), 0);
});

test("formatMistakesForPrompt formats clean AI-ready Markdown with and without optional fields", () => {
  assert.equal(formatMistakesForPrompt([]), "");

  const storage = new MemoryStorage();
  const r1 = addMistake(
    {
      category: "citation",
      selectedText: "מילה `עם` גרש",
      context: "Wrong verse number\nshould be 3:4",
      location: {
        view: "reader",
        urlPath: "/maamar/vayeshev-5671-01/2?footnote=1",
        maamarId: "vayeshev-5671-01",
        maamarHeaderHe: "פרשת וישב תרע״א",
        segIndex: 2,
        subIndex: 1,
        targetType: "citation",
        targetId: "cit-1",
        targetRef: "Genesis 2:1",
        targetSnippet: "ויכולו השמים",
      },
    },
    storage,
  );

  const r2 = addMistake(
    {
      category: "nikud",
      location: { view: "topics", urlPath: "/topics" },
    },
    storage,
  );

  const prompt = formatMistakesForPrompt([r1, r2]);
  assert.match(prompt, /Please fix the following reported mistakes in Shem MiShmuel \(2 items\):/);
  assert.match(prompt, /1\. \*\*\[citation\]\*\* `vayeshev-5671-01` · Segment 2\.1 \(פרשת וישב תרע״א\)/);
  assert.match(prompt, /- URL: `\/maamar\/vayeshev-5671-01\/2\?footnote=1`/);
  assert.match(prompt, /- Target: `citation` · id=`cit-1` · ref=`Genesis 2:1` · current="ויכולו השמים"/);
  assert.match(prompt, /- Selected text: ``מילה `עם` גרש``/);
  assert.match(prompt, /- Context: Wrong verse number should be 3:4/);
  assert.match(prompt, /2\. \*\*\[nikud\]\*\* View: `topics`/);
  assert.doesNotMatch(prompt, /\n2\. \*\*\[nikud\]\*\*[\s\S]*- Context:/);
});

test("exportMistakesJson and importMistakesJson round-trip, merge, and reject invalid JSON", () => {
  const s1 = new MemoryStorage();
  const a = addMistake(
    {
      category: "nikud",
      selectedText: "חִיּוּת",
      context: "Extra dagesh",
      location: { maamarId: "vayeshev-5671-01", segIndex: 2 },
    },
    s1,
  );

  const json = exportMistakesJson(getMistakes(s1));
  const parsed = JSON.parse(json) as MistakesExport;
  assert.equal(parsed.version, 1);
  assert.equal(parsed.count, 1);
  assert.equal(parsed.mistakes.length, 1);

  // Import into a store that already has another item + same id update
  const s2 = new MemoryStorage();
  const b = addMistake({ category: "other", context: "Existing item" }, s2);
  const res = importMistakesJson(json, { merge: true }, s2);
  assert.equal(res.imported, 1);
  assert.equal(res.total, 2);
  const ids = getMistakes(s2).map((m) => m.id);
  assert.ok(ids.includes(a.id));
  assert.ok(ids.includes(b.id));

  // Bare array import with merge=false
  const resReplace = importMistakesJson(JSON.stringify([{ id: "err-x", category: "gloss" }]), { merge: false }, s2);
  assert.equal(resReplace.imported, 1);
  assert.equal(resReplace.total, 1);
  assert.equal(getMistakes(s2)[0]?.id, "err-x");

  assert.throws(() => importMistakesJson("{bad json", {}, s2), /Invalid mistakes JSON/);
  assert.throws(
    () => importMistakesJson(JSON.stringify({ mistakes: ["not-an-object"] }), {}, s2),
    /Invalid mistakes JSON/,
  );
});
