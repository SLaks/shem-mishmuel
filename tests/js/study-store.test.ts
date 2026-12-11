import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";

import {
  addSegmentHighlight,
  exportStudyData,
  getAllHighlights,
  getAllNotes,
  getBookmarks,
  getLastRead,
  getLearnedSet,
  getSegmentHighlights,
  getSegmentNote,
  importStudyData,
  isMaamarLearned,
  isSegmentBookmarked,
  removeSegmentHighlight,
  saveSegmentNote,
  setLastRead,
  toggleMaamarLearned,
  toggleSegmentBookmark,
} from "../../web/study-store.js";
import type { StudyExport } from "../../web/study-store.js";

const KEYS = {
  learned: "sm_learned_v1",
  bookmarks: "sm_bookmarks_v1",
  notes: "sm_notes_v1",
  highlights: "sm_highlights_v1",
  lastRead: "sm_last_read_v1",
} as const;

/** In-memory `localStorage` with switchable failure modes (quota / private mode). */
class MemoryStorage {
  readonly items = new Map<string, string>();
  failWrites = false;
  failReads = false;
  writes = 0;

  getItem(key: string): string | null {
    if (this.failReads) throw new Error("SecurityError: storage disabled");
    return this.items.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    if (this.failWrites) throw new Error("QuotaExceededError");
    this.writes++;
    this.items.set(key, value);
  }
}

let storage: MemoryStorage;

function installStorage(value: unknown): void {
  Object.defineProperty(globalThis, "localStorage", { value, configurable: true, writable: true });
}

beforeEach(() => {
  storage = new MemoryStorage();
  installStorage(storage);
});

afterEach(() => {
  Reflect.deleteProperty(globalThis, "localStorage");
});

describe("learned maamarim", () => {
  it("toggles membership and persists it as a JSON array", () => {
    assert.equal(isMaamarLearned("a"), false);
    assert.equal(toggleMaamarLearned("a"), true);
    assert.equal(toggleMaamarLearned("b"), true);
    assert.equal(isMaamarLearned("a"), true);
    assert.deepEqual(JSON.parse(storage.items.get(KEYS.learned) ?? "null"), ["a", "b"]);
    assert.equal(toggleMaamarLearned("a"), false);
    assert.deepEqual([...getLearnedSet()], ["b"]);
  });

  it("recovers from corrupt JSON and non-array payloads", () => {
    storage.items.set(KEYS.learned, "{not json");
    assert.deepEqual([...getLearnedSet()], []);
    storage.items.set(KEYS.learned, JSON.stringify({ a: true }));
    assert.deepEqual([...getLearnedSet()], []);
    assert.equal(toggleMaamarLearned("a"), true, "a corrupt payload is overwritten on the next write");
    assert.deepEqual(JSON.parse(storage.items.get(KEYS.learned) ?? "null"), ["a"]);
  });

  it("re-reads storage on every call so another tab's writes are never clobbered by a stale cache", () => {
    toggleMaamarLearned("a");
    // Simulate a concurrent tab writing directly to shared storage.
    storage.items.set(KEYS.learned, JSON.stringify(["a", "from-other-tab"]));
    toggleMaamarLearned("b");
    assert.deepEqual([...getLearnedSet()].sort(), ["a", "b", "from-other-tab"]);
  });
});

describe("bookmarks", () => {
  it("adds newest-first, truncates snippets to 120 chars, and toggles off", () => {
    const long = "א".repeat(200);
    assert.equal(toggleSegmentBookmark({ maamarId: "m", segIndex: 1, snippetHe: long, titleHe: "כותרת" }), true);
    assert.equal(toggleSegmentBookmark({ maamarId: "m", segIndex: 2 }), true);
    const list = getBookmarks();
    assert.deepEqual(
      list.map((b) => b.segIndex),
      [2, 1],
    );
    assert.equal(list[1]?.snippetHe.length, 120);
    assert.equal(list[1].titleHe, "כותרת");
    assert.equal(list[0]?.subIndex, null);
    assert.ok(!Number.isNaN(Date.parse(list[0].createdAt)));

    assert.equal(toggleSegmentBookmark({ maamarId: "m", segIndex: 1 }), false);
    assert.deepEqual(
      getBookmarks().map((b) => b.segIndex),
      [2],
    );
  });

  it("treats a missing subIndex and null subIndex as the same bookmark but distinguishes sub-segments", () => {
    toggleSegmentBookmark({ maamarId: "m", segIndex: 3, subIndex: 2 });
    assert.equal(isSegmentBookmarked("m", 3, 2), true);
    assert.equal(isSegmentBookmarked("m", 3), false);
    assert.equal(isSegmentBookmarked("m", 3, null), false);

    toggleSegmentBookmark({ maamarId: "m", segIndex: 3 });
    assert.equal(isSegmentBookmarked("m", 3), true);
    assert.equal(isSegmentBookmarked("m", 3, null), true);
    assert.equal(getBookmarks().length, 2);

    // Legacy records without a subIndex field still match null lookups.
    storage.items.set(KEYS.bookmarks, JSON.stringify([{ maamarId: "legacy", segIndex: 1 }]));
    assert.equal(isSegmentBookmarked("legacy", 1), true);
    assert.equal(toggleSegmentBookmark({ maamarId: "legacy", segIndex: 1, subIndex: null }), false);
  });

  it("returns [] for non-array payloads and does not match across maamarim or by string index", () => {
    storage.items.set(KEYS.bookmarks, JSON.stringify({ oops: 1 }));
    assert.deepEqual(getBookmarks(), []);
    toggleSegmentBookmark({ maamarId: "m", segIndex: 1 });
    assert.equal(isSegmentBookmarked("other", 1), false);
    assert.equal(isSegmentBookmarked("m", "1" as unknown as number), false);
  });
});

describe("notes", () => {
  it("saves trimmed notes keyed by maamar:segment and deletes on blank text", () => {
    const saved = saveSegmentNote("m", 4, "  הערה  \n", "כותרת");
    assert.equal(saved?.text, "הערה");
    assert.equal(saved.titleHe, "כותרת");
    assert.equal(getSegmentNote("m", 4)?.text, "הערה");
    assert.deepEqual(Object.keys(getAllNotes()), ["m:4"]);

    assert.equal(saveSegmentNote("m", 4, "   "), null);
    assert.equal(getSegmentNote("m", 4), null);
    assert.equal(saveSegmentNote("m", 5, null), null);
    assert.equal(saveSegmentNote("m", 6, undefined), null);
    assert.deepEqual(getAllNotes(), {});
  });

  it("overwrites an existing note and refreshes updatedAt", async () => {
    const first = saveSegmentNote("m", 1, "one");
    await new Promise((r) => setTimeout(r, 5));
    const second = saveSegmentNote("m", 1, "two");
    assert.equal(getSegmentNote("m", 1)?.text, "two");
    assert.ok((second?.updatedAt ?? "") > (first?.updatedAt ?? ""));
  });

  it("ignores array / primitive payloads in the notes slot", () => {
    storage.items.set(KEYS.notes, JSON.stringify(["x"]));
    assert.deepEqual(getAllNotes(), {});
    storage.items.set(KEYS.notes, "42");
    assert.deepEqual(getAllNotes(), {});
    storage.items.set(KEYS.notes, "null");
    assert.deepEqual(getAllNotes(), {});
    assert.equal(getSegmentNote("m", 1), null);
  });
});

describe("highlights", () => {
  it("adds trimmed unique highlights and removes them, deleting the key when empty", () => {
    assert.deepEqual(addSegmentHighlight("m", 1, "   "), []);
    assert.deepEqual(addSegmentHighlight("m", 1, null), []);
    assert.equal(storage.writes, 0, "blank highlights never touch storage");

    addSegmentHighlight("m", 1, " אור ");
    const list = addSegmentHighlight("m", 1, "אור");
    assert.equal(list.length, 1, "duplicates are ignored");
    addSegmentHighlight("m", 1, "חושך");
    assert.deepEqual(
      getSegmentHighlights("m", 1).map((h) => h.text),
      ["אור", "חושך"],
    );

    assert.deepEqual(
      removeSegmentHighlight("m", 1, "אור").map((h) => h.text),
      ["חושך"],
    );
    assert.deepEqual(removeSegmentHighlight("m", 1, "חושך"), []);
    assert.deepEqual(getAllHighlights(), {});
    assert.deepEqual(removeSegmentHighlight("m", 99, "nothing"), []);
  });

  it("tolerates corrupt per-segment and root payloads", () => {
    storage.items.set(KEYS.highlights, JSON.stringify({ "m:1": "not-an-array" }));
    assert.deepEqual(getSegmentHighlights("m", 1), []);
    assert.equal(addSegmentHighlight("m", 1, "x").length, 1);
    storage.items.set(KEYS.highlights, JSON.stringify([1, 2]));
    assert.deepEqual(getAllHighlights(), {});
  });
});

describe("last read", () => {
  it("stores defaults, ignores calls without a maamarId, and survives corrupt data", () => {
    assert.equal(getLastRead(), null);
    setLastRead({ maamarId: null });
    setLastRead({});
    assert.equal(getLastRead(), null);

    setLastRead({ maamarId: "m" });
    const lr = getLastRead();
    assert.equal(lr?.maamarId, "m");
    assert.equal(lr.segIndex, 1);
    assert.equal(lr.subIndex, null);
    assert.equal(lr.titleHe, "");

    setLastRead({ maamarId: "n", segIndex: 7, subIndex: 2, titleHe: "ת" });
    assert.equal(getLastRead()?.segIndex, 7);

    storage.items.set(KEYS.lastRead, "{oops");
    assert.equal(getLastRead(), null);
  });
});

describe("storage failures (quota exceeded, private mode, disabled storage)", () => {
  it("swallows setItem failures so UI actions never throw", () => {
    storage.failWrites = true;
    assert.doesNotThrow(() => toggleMaamarLearned("a"));
    assert.doesNotThrow(() => toggleSegmentBookmark({ maamarId: "m", segIndex: 1 }));
    assert.doesNotThrow(() => saveSegmentNote("m", 1, "x"));
    assert.doesNotThrow(() => addSegmentHighlight("m", 1, "x"));
    assert.doesNotThrow(() => {
      setLastRead({ maamarId: "m" });
    });
    assert.equal(storage.items.size, 0);
    assert.equal(isMaamarLearned("a"), false, "nothing persisted when writes fail");
  });

  it("falls back to empty defaults when getItem throws", () => {
    storage.items.set(KEYS.learned, JSON.stringify(["a"]));
    storage.failReads = true;
    assert.deepEqual([...getLearnedSet()], []);
    assert.deepEqual(getBookmarks(), []);
    assert.deepEqual(getAllNotes(), {});
    assert.equal(getLastRead(), null);
  });

  it("falls back to defaults when localStorage itself is missing", () => {
    Reflect.deleteProperty(globalThis, "localStorage");
    assert.deepEqual([...getLearnedSet()], []);
    assert.doesNotThrow(() => toggleMaamarLearned("a"));
    assert.doesNotThrow(() => exportStudyData());
  });
});

describe("export / import", () => {
  it("round-trips learned, bookmarks, notes, and highlights (lastRead is intentionally excluded)", () => {
    toggleMaamarLearned("a");
    toggleSegmentBookmark({ maamarId: "a", segIndex: 2, titleHe: "t" });
    saveSegmentNote("a", 2, "note");
    addSegmentHighlight("a", 2, "hl");
    setLastRead({ maamarId: "a" });

    const json = exportStudyData();
    const parsed = JSON.parse(json) as StudyExport;
    assert.equal(parsed.version, 1);
    assert.deepEqual(parsed.learned, ["a"]);
    assert.equal(Object.hasOwn(parsed, "lastRead"), false);

    installStorage(new MemoryStorage());
    importStudyData(json);
    assert.equal(isMaamarLearned("a"), true);
    assert.equal(isSegmentBookmarked("a", 2), true);
    assert.equal(getSegmentNote("a", 2)?.text, "note");
    assert.deepEqual(
      getSegmentHighlights("a", 2).map((h) => h.text),
      ["hl"],
    );
    assert.equal(getLastRead(), null);
  });

  it("only overwrites the sections present with the right shape", () => {
    toggleMaamarLearned("keep");
    saveSegmentNote("m", 1, "keep-note");
    importStudyData(JSON.stringify({ learned: "not-array", bookmarks: [{ maamarId: "b", segIndex: 1 }] }));
    assert.equal(isMaamarLearned("keep"), true);
    assert.equal(getSegmentNote("m", 1)?.text, "keep-note");
    assert.equal(isSegmentBookmarked("b", 1), true);

    importStudyData(JSON.stringify({ learned: [] }));
    assert.equal(isMaamarLearned("keep"), false);
  });

  it("rejects malformed JSON and non-object roots", () => {
    assert.throws(() => {
      importStudyData("{bad");
    }, SyntaxError);
    assert.throws(() => {
      importStudyData("null");
    }, /Invalid study backup JSON/);
    assert.throws(() => {
      importStudyData("42");
    }, /Invalid study backup JSON/);
    assert.throws(() => {
      importStudyData('"str"');
    }, /Invalid study backup JSON/);
  });

  it("an imported array in the notes slot is stored but read back safely as {}", () => {
    importStudyData(JSON.stringify({ notes: ["x"], highlights: ["y"] }));
    assert.deepEqual(getAllNotes(), {});
    assert.deepEqual(getAllHighlights(), {});
  });
});
