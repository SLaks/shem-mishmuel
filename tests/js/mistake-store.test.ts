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
  locateSelectionInSource,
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
  assert.match(prompt, /Systemic Root-Cause & Process-Audit Protocol:/);
  assert.match(prompt, /ingest_user_report\.py --audit-process/);
  assert.match(prompt, /docs\/reports\/sefaria-improvement-opportunities\.md/);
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

/* --------------------------------------------------------------------------
   Corner cases: storage failures, corrupt payloads, normalization, formatting
   -------------------------------------------------------------------------- */

class FailingStorage implements MistakeStorage {
  readonly #items = new Map<string, string>();
  failReads = false;
  failWrites = false;

  getItem(key: string): string | null {
    if (this.failReads) throw new Error("SecurityError");
    return this.#items.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    if (this.failWrites) throw new Error("QuotaExceededError");
    this.#items.set(key, value);
  }
}

test("getMistakes tolerates corrupt, non-array, and non-object payloads", () => {
  const storage = new MemoryStorage();
  storage.setItem("sm_mistakes_v1", "{not json");
  assert.deepEqual(getMistakes(storage), []);
  storage.setItem("sm_mistakes_v1", JSON.stringify({ mistakes: [] }));
  assert.deepEqual(getMistakes(storage), []);
  storage.setItem("sm_mistakes_v1", JSON.stringify([null, 5, "x", [1], { id: "err-ok", category: "typo" }]));
  const list = getMistakes(storage);
  assert.equal(list.length, 1);
  assert.equal(list[0]?.id, "err-ok");
  assert.equal(list[0].location.view, "reader");
});

test("storage read/write failures never throw out of the store", () => {
  const storage = new FailingStorage();
  storage.failWrites = true;
  const rec = addMistake({ category: "nikud", context: "x" }, storage);
  assert.ok(rec.id.startsWith("err-"), "the record is still returned for the UI");
  assert.equal(getMistakeCount(storage), 0, "but nothing is persisted");
  assert.doesNotThrow(() => {
    clearMistakes(storage);
  });

  storage.failWrites = false;
  addMistake({ category: "nikud" }, storage);
  storage.failReads = true;
  assert.deepEqual(getMistakes(storage), []);
  assert.equal(getSegmentMistakeCount("m", 1, storage), 0);
});

test("falls back to globalThis.localStorage and then to a no-op store when none exists", () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const fallback = new MemoryStorage();
  Object.defineProperty(globalThis, "localStorage", { value: fallback, configurable: true, writable: true });
  try {
    addMistake({ category: "gloss" });
    assert.equal(getMistakeCount(), 1);
    assert.equal(getMistakeCount(fallback), 1);

    Reflect.deleteProperty(globalThis, "localStorage");
    assert.deepEqual(getMistakes(), []);
    assert.doesNotThrow(() => addMistake({ category: "gloss" }));
  } finally {
    Reflect.deleteProperty(globalThis, "localStorage");
    if (original) Object.defineProperty(globalThis, "localStorage", original);
  }
});

test("location normalization coerces numeric strings and drops invalid indices and blank strings", () => {
  const storage = new MemoryStorage();
  const rec = addMistake(
    {
      location: {
        view: "  ",
        urlPath: "   ",
        maamarId: "  m-1  ",
        segIndex: "3" as unknown as number,
        subIndex: 0,
        targetType: "",
      },
    },
    storage,
  );
  assert.equal(rec.location.view, "reader");
  assert.equal(rec.location.urlPath, null);
  assert.equal(rec.location.maamarId, "m-1");
  assert.equal(rec.location.segIndex, 3);
  assert.equal(rec.location.subIndex, null);
  assert.equal(rec.location.targetType, null);

  for (const bad of [-1, 1.5, Number.NaN, "abc"]) {
    const r = addMistake({ location: { segIndex: bad as number } }, storage);
    assert.equal(r.location.segIndex, null, `segIndex ${String(bad)}`);
  }
  const arrLoc = addMistake({ location: ["x"] as unknown as Record<string, never> }, storage);
  assert.equal(arrLoc.location.view, "reader");
});

test("getSegmentMistakeCount rejects blank ids and invalid segment indices", () => {
  const storage = new MemoryStorage();
  addMistake({ location: { maamarId: "m", segIndex: 1 } }, storage);
  addMistake({ location: { maamarId: "m", segIndex: 1 } }, storage);
  assert.equal(getSegmentMistakeCount("m", 1, storage), 2);
  assert.equal(getSegmentMistakeCount(" m ", 1, storage), 2);
  assert.equal(getSegmentMistakeCount("", 1, storage), 0);
  assert.equal(getSegmentMistakeCount("m", 0, storage), 0);
  assert.equal(getSegmentMistakeCount("m", Number.NaN, storage), 0);
});

test("ids are unique even under rapid-fire adds, with and without crypto.randomUUID", () => {
  const storage = new MemoryStorage();
  const ids = new Set<string>();
  for (let i = 0; i < 200; i++) ids.add(addMistake({ context: String(i) }, storage).id);
  assert.equal(ids.size, 200);

  const original = Object.getOwnPropertyDescriptor(globalThis, "crypto");
  Object.defineProperty(globalThis, "crypto", { value: {}, configurable: true, writable: true });
  try {
    const fallbackIds = new Set<string>();
    for (let i = 0; i < 50; i++) fallbackIds.add(addMistake({}, storage).id);
    assert.equal(fallbackIds.size, 50);
    for (const id of fallbackIds) assert.match(id, /^err-[0-9a-z]+-[0-9a-z]+$/);
  } finally {
    if (original) Object.defineProperty(globalThis, "crypto", original);
  }
  assert.equal(getMistakeCount(storage), 250, "no add was lost across interleaved writes");
});

test("updateMistake preserves untouched fields, coerces invalid categories, and refreshes updatedAt", async () => {
  const storage = new MemoryStorage();
  const rec = addMistake({ category: "nikud", selectedText: "a", context: "b", location: { maamarId: "m" } }, storage);
  await new Promise((r) => setTimeout(r, 5));
  const upd = updateMistake(rec.id, { context: "  new  " }, storage);
  assert.ok(upd);
  assert.equal(upd.category, "nikud");
  assert.equal(upd.selectedText, "a");
  assert.equal(upd.context, "new");
  assert.equal(upd.createdAt, rec.createdAt);
  assert.ok(upd.updatedAt > rec.updatedAt);
  assert.equal(upd.location.maamarId, "m");

  assert.equal(updateMistake(rec.id, { category: "bogus" }, storage)?.category, "other");
  assert.equal(updateMistake("", { context: "x" }, storage), null);
  assert.equal(updateMistake(rec.id, {}, storage)?.context, "new");
});

test("removeMistake with an unknown id is a no-op", () => {
  const storage = new MemoryStorage();
  addMistake({}, storage);
  assert.equal(removeMistake("err-missing", storage).length, 1);
  assert.equal(removeMistake("", storage).length, 1);
});

test("formatMistakesForPrompt uses singular wording and fences backticks safely", () => {
  const storage = new MemoryStorage();
  const leading = addMistake({ selectedText: "`start", context: "line1\r\n\r\nline2" }, storage);
  const triple = addMistake({ selectedText: "a ``` b" }, storage);

  const single = formatMistakesForPrompt([leading]);
  assert.match(single, /\(1 item\):/);
  assert.match(single, /- Selected text: `` `start ``/);
  assert.match(single, /- Context: line1 line2/);
  assert.match(single, /1\. \*\*\[other\]\*\* View: `reader`/);

  assert.match(formatMistakesForPrompt([triple]), /- Selected text: ````a ``` b````/);
});

test("formatMistakesForPrompt renders a maamar without segment and a target with only a type", () => {
  const storage = new MemoryStorage();
  const rec = addMistake(
    { category: "parallel", location: { maamarId: "m", targetType: "selfref" } },
    storage,
  );
  const prompt = formatMistakesForPrompt([rec]);
  assert.match(prompt, /1\. \*\*\[parallel\]\*\* `m`\n/);
  assert.match(prompt, /- Target: `selfref`\n?/);
  assert.doesNotMatch(prompt, /Segment/);
  assert.equal(formatMistakesForPrompt(null as unknown as []), "");
});

test("import merge keeps newest-first order and lets incoming records win on id collisions", () => {
  const storage = new MemoryStorage();
  importMistakesJson(
    JSON.stringify([
      { id: "err-old", category: "typo", context: "old", createdAt: "2026-01-01T00:00:00.000Z" },
      { id: "err-mid", category: "typo", context: "mid", createdAt: "2026-06-01T00:00:00.000Z" },
    ]),
    { merge: false },
    storage,
  );
  const res = importMistakesJson(
    JSON.stringify({
      mistakes: [
        { id: "err-mid", category: "gloss", context: "replaced", createdAt: "2026-06-01T00:00:00.000Z" },
        { id: "err-new", category: "nikud", createdAt: "2026-12-01T00:00:00.000Z" },
      ],
    }),
    {},
    storage,
  );
  assert.deepEqual(res, { imported: 2, total: 3 });
  const list = getMistakes(storage);
  assert.deepEqual(
    list.map((m) => m.id),
    ["err-new", "err-mid", "err-old"],
  );
  assert.equal(list[1]?.context, "replaced");
  assert.equal(list[1].category, "gloss");
});

test("import rejects non-container roots and accepts an empty list", () => {
  const storage = new MemoryStorage();
  addMistake({}, storage);
  for (const raw of ["null", "42", '"str"', "{}", JSON.stringify({ mistakes: "x" }), JSON.stringify([null])]) {
    assert.throws(() => importMistakesJson(raw, {}, storage), /Invalid mistakes JSON/, raw);
  }
  assert.equal(getMistakeCount(storage), 1, "failed imports leave existing data intact");
  assert.deepEqual(importMistakesJson("[]", { merge: false }, storage), { imported: 0, total: 0 });
});

test("exportMistakesJson normalizes records and skips junk", () => {
  const parsed = JSON.parse(
    exportMistakesJson([null, { id: "err-1", category: "bad" }] as unknown as MistakesExport["mistakes"]),
  ) as MistakesExport;
  assert.equal(parsed.count, 1);
  assert.equal(parsed.mistakes[0]?.category, "other");
  assert.equal((JSON.parse(exportMistakesJson(null as unknown as [])) as MistakesExport).count, 0);
});

test("getMistakeCategoryLabel defaults to Hebrew", () => {
  assert.equal(getMistakeCategoryLabel("typo"), "טעות דפוס / צ״ל");
  assert.equal(getMistakeCategoryLabel(""), "ממשק / אחר");
});

test("locateSelectionInSource maps vocalized/punctuated selections to raw offsets and disambiguates repeats", () => {
  const sourceRaw = "וזהו ענין הכתוב ויכלו השמים, ואמרו חז\"ל על ענין הכתוב הזה בפרטיות";
  const single = locateSelectionInSource(sourceRaw, "וַיְכֻלּוּ הַשָּׁמַיִם");
  assert.ok(single);
  assert.equal(sourceRaw.slice(single.rawCharStart, single.rawCharEnd), "ויכלו השמים");
  assert.equal(single.occurrenceIndex, 1);
  assert.equal(single.occurrenceTotal, 1);

  const second = locateSelectionInSource(sourceRaw, "עִנְיַן הַכָּתוּב", {
    prefix: "חזל על",
    suffix: "הזה",
  });
  assert.ok(second);
  assert.equal(second.occurrenceIndex, 2);
  assert.equal(second.occurrenceTotal, 2);
  assert.equal(sourceRaw.slice(second.rawCharStart, second.rawCharEnd), "ענין הכתוב");
  assert.ok(second.rawCharStart > 30);

  const byIdx = locateSelectionInSource(sourceRaw, "ענין הכתוב", { occurrenceIndex: 1 });
  assert.ok(byIdx);
  assert.equal(byIdx.occurrenceIndex, 1);
  assert.equal(byIdx.rawCharStart, sourceRaw.indexOf("ענין הכתוב"));

  assert.equal(locateSelectionInSource("", "שלום"), null);
  assert.equal(locateSelectionInSource(sourceRaw, "לא נמצא בכלל"), null);
});

test("selection offset fields (including zero start) persist in JSON and format into AI prompt", () => {
  const storage = new MemoryStorage();
  const rec = addMistake(
    {
      category: "nikud",
      selectedText: "בְּרֵאשִׁית",
      location: {
        maamarId: "vayeshev-5671-01",
        segIndex: 1,
        targetType: "selection",
        containerType: "makor",
        charStart: 0,
        charEnd: 11,
        rawCharStart: 0,
        rawCharEnd: 6,
        occurrenceIndex: 1,
        occurrenceTotal: 2,
        prefix: null,
        suffix: "בָּרָא אֱלֹהִים",
      },
    },
    storage,
  );
  assert.equal(rec.location.charStart, 0);
  assert.equal(rec.location.rawCharStart, 0);

  const prompt = formatMistakesForPrompt([rec]);
  assert.match(prompt, /container=`makor`/);
  assert.match(prompt, /offset=`0–11`/);
  assert.match(prompt, /raw=`0–6`/);
  assert.match(prompt, /match=`1\/2`/);
  assert.match(prompt, /\(around: `\[בְּרֵאשִׁית\]בָּרָא אֱלֹהִים…`\)/);

  const roundTrip = new MemoryStorage();
  importMistakesJson(exportMistakesJson([rec]), { merge: false }, roundTrip);
  const loaded = getMistakes(roundTrip)[0];
  assert.ok(loaded);
  assert.equal(loaded.location.charStart, 0);
  assert.equal(loaded.location.rawCharStart, 0);
  assert.equal(loaded.location.occurrenceTotal, 2);
  assert.equal(loaded.location.suffix, "בָּרָא אֱלֹהִים");
});
