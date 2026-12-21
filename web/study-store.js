/**
 * Client-side Study Tracker, Bookmarks, Personal Notes & Highlights Store
 * Persisted in localStorage with JSON export/import.
 */

const KEYS = {
  learned: "sm_learned_v1",
  bookmarks: "sm_bookmarks_v1",
  notes: "sm_notes_v1",
  highlights: "sm_highlights_v1",
  lastRead: "sm_last_read_v1",
  chazarah: "sm_chazarah_v1",
  studyTable: "sm_study_table_v1",
};

function readJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function writeJson(key, val) {
  try {
    localStorage.setItem(key, JSON.stringify(val));
  } catch {
    // ignore quota / private-mode errors
  }
}

export function getLearnedSet() {
  const arr = readJson(KEYS.learned, []);
  return new Set(Array.isArray(arr) ? arr : []);
}

export function isMaamarLearned(maamarId) {
  return getLearnedSet().has(maamarId);
}

export function toggleMaamarLearned(maamarId) {
  const set = getLearnedSet();
  if (set.has(maamarId)) set.delete(maamarId);
  else set.add(maamarId);
  writeJson(KEYS.learned, Array.from(set));
  return set.has(maamarId);
}

export function getBookmarks() {
  const arr = readJson(KEYS.bookmarks, []);
  return Array.isArray(arr) ? arr : [];
}

export function isSegmentBookmarked(maamarId, segIndex, subIndex = null) {
  return getBookmarks().some(
    (b) => b.maamarId === maamarId && b.segIndex === segIndex && (b.subIndex ?? null) === (subIndex ?? null)
  );
}

export function toggleSegmentBookmark({ maamarId, segIndex, subIndex = null, titleHe = "", snippetHe = "" }) {
  const list = getBookmarks();
  const idx = list.findIndex(
    (b) => b.maamarId === maamarId && b.segIndex === segIndex && (b.subIndex ?? null) === (subIndex ?? null)
  );
  let added = false;
  if (idx >= 0) {
    list.splice(idx, 1);
  } else {
    list.unshift({
      maamarId,
      segIndex,
      subIndex: subIndex ?? null,
      titleHe,
      snippetHe: snippetHe.slice(0, 120),
      createdAt: new Date().toISOString(),
    });
    added = true;
  }
  writeJson(KEYS.bookmarks, list);
  return added;
}

export function getAllNotes() {
  const obj = readJson(KEYS.notes, {});
  return obj && typeof obj === "object" && !Array.isArray(obj) ? obj : {};
}

export function getSegmentNote(maamarId, segIndex) {
  const notes = getAllNotes();
  return notes[`${maamarId}:${segIndex}`] || null;
}

export function saveSegmentNote(maamarId, segIndex, text, titleHe = "") {
  const notes = getAllNotes();
  const key = `${maamarId}:${segIndex}`;
  const trimmed = String(text || "").trim();
  if (!trimmed) {
    delete notes[key];
  } else {
    notes[key] = {
      maamarId,
      segIndex,
      titleHe,
      text: trimmed,
      updatedAt: new Date().toISOString(),
    };
  }
  writeJson(KEYS.notes, notes);
  return notes[key] || null;
}

export function getAllHighlights() {
  const obj = readJson(KEYS.highlights, {});
  return obj && typeof obj === "object" && !Array.isArray(obj) ? obj : {};
}

export function getSegmentHighlights(maamarId, segIndex) {
  const all = getAllHighlights();
  return Array.isArray(all[`${maamarId}:${segIndex}`]) ? all[`${maamarId}:${segIndex}`] : [];
}

export function addSegmentHighlight(maamarId, segIndex, text) {
  const clean = String(text || "").trim();
  if (!clean) return [];
  const all = getAllHighlights();
  const key = `${maamarId}:${segIndex}`;
  const list = Array.isArray(all[key]) ? all[key] : [];
  if (!list.some((h) => h.text === clean)) {
    list.push({ text: clean, createdAt: new Date().toISOString() });
    all[key] = list;
    writeJson(KEYS.highlights, all);
  }
  return list;
}

export function removeSegmentHighlight(maamarId, segIndex, text) {
  const all = getAllHighlights();
  const key = `${maamarId}:${segIndex}`;
  const list = Array.isArray(all[key]) ? all[key] : [];
  const next = list.filter((h) => h.text !== text);
  if (next.length) all[key] = next;
  else delete all[key];
  writeJson(KEYS.highlights, all);
  return next;
}

export function getLastRead() {
  return readJson(KEYS.lastRead, null);
}

export function setLastRead({ maamarId, segIndex = 1, subIndex = null, titleHe = "" }) {
  if (!maamarId) return;
  writeJson(KEYS.lastRead, {
    maamarId,
    segIndex,
    subIndex,
    titleHe,
    updatedAt: new Date().toISOString(),
  });
}

export function getChazarahCards() {
  const arr = readJson(KEYS.chazarah, []);
  return Array.isArray(arr) ? arr : [];
}

export function upsertChazarahCards(newCards) {
  if (!Array.isArray(newCards) || newCards.length === 0) return getChazarahCards();
  const existing = getChazarahCards();
  const byId = new Map(existing.map((c) => [c.cardId, c]));
  for (const card of newCards) {
    if (card && card.cardId && !byId.has(card.cardId)) {
      byId.set(card.cardId, card);
    }
  }
  const merged = Array.from(byId.values());
  writeJson(KEYS.chazarah, merged);
  return merged;
}

export function updateChazarahCard(updatedCard) {
  if (!updatedCard || !updatedCard.cardId) return getChazarahCards();
  const existing = getChazarahCards();
  const next = existing.map((c) => (c.cardId === updatedCard.cardId ? updatedCard : c));
  writeJson(KEYS.chazarah, next);
  return next;
}

export function removeChazarahCardsForMaamar(maamarId) {
  const next = getChazarahCards().filter((c) => c.maamarId !== maamarId);
  writeJson(KEYS.chazarah, next);
  return next;
}

export function getStudyTableItems() {
  const arr = readJson(KEYS.studyTable, []);
  return Array.isArray(arr) ? arr : [];
}

export function addStudyTableItem(item) {
  if (!item || !item.id) return getStudyTableItems();
  const list = getStudyTableItems();
  if (list.some((x) => x.id === item.id)) return list;
  const idx = list.length;
  const col = idx % 3;
  const row = Math.floor(idx / 3);
  const enriched = {
    ...item,
    x: typeof item.x === "number" ? item.x : 740 - col * 300,
    y: typeof item.y === "number" ? item.y : 20 + row * 150,
    order: typeof item.order === "number" ? item.order : idx,
    createdAt: item.createdAt || new Date().toISOString(),
  };
  const next = [...list, enriched];
  writeJson(KEYS.studyTable, next);
  return next;
}

export function removeStudyTableItem(itemId) {
  const next = getStudyTableItems()
    .filter((x) => x.id !== itemId)
    .map((x, idx) => ({ ...x, order: idx }));
  writeJson(KEYS.studyTable, next);
  return next;
}

export function moveStudyTableItemPosition(itemId, x, y) {
  const clampedX = Math.max(0, Math.min(900, Math.round(x)));
  const clampedY = Math.max(0, Math.min(900, Math.round(y)));
  const next = getStudyTableItems().map((item) =>
    item.id === itemId ? { ...item, x: clampedX, y: clampedY } : item
  );
  writeJson(KEYS.studyTable, next);
  return next;
}

export function reorderStudyTableItem(itemId, delta) {
  const list = [...getStudyTableItems()].sort((a, b) => a.order - b.order);
  const idx = list.findIndex((x) => x.id === itemId);
  const targetIdx = idx + delta;
  if (idx < 0 || targetIdx < 0 || targetIdx >= list.length) return list;
  const [moved] = list.splice(idx, 1);
  list.splice(targetIdx, 0, moved);
  const next = list.map((x, i) => ({ ...x, order: i }));
  writeJson(KEYS.studyTable, next);
  return next;
}

export function clearStudyTable() {
  writeJson(KEYS.studyTable, []);
  return [];
}

export function exportStudyData() {
  return JSON.stringify(
    {
      version: 1,
      exportedAt: new Date().toISOString(),
      learned: Array.from(getLearnedSet()),
      bookmarks: getBookmarks(),
      notes: getAllNotes(),
      highlights: getAllHighlights(),
      chazarah: getChazarahCards(),
      studyTable: getStudyTableItems(),
    },
    null,
    2
  );
}

export function importStudyData(rawJson) {
  const parsed = JSON.parse(rawJson);
  if (!parsed || typeof parsed !== "object") throw new Error("Invalid study backup JSON");
  if (Array.isArray(parsed.learned)) writeJson(KEYS.learned, parsed.learned);
  if (Array.isArray(parsed.bookmarks)) writeJson(KEYS.bookmarks, parsed.bookmarks);
  if (parsed.notes && typeof parsed.notes === "object") writeJson(KEYS.notes, parsed.notes);
  if (parsed.highlights && typeof parsed.highlights === "object") writeJson(KEYS.highlights, parsed.highlights);
  if (Array.isArray(parsed.chazarah)) writeJson(KEYS.chazarah, parsed.chazarah);
  if (Array.isArray(parsed.studyTable)) writeJson(KEYS.studyTable, parsed.studyTable);
}
