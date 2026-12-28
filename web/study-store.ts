/**
 * Client-side Study Tracker, Bookmarks, Personal Notes & Highlights Store
 * Persisted in localStorage with JSON export/import.
 */

import type { ChazarahCard, StudyTableItem } from "./src/lib/chazarahAndTable.ts";

export interface Bookmark {
  maamarId: string;
  segIndex: number;
  subIndex: number | null;
  titleHe: string;
  snippetHe: string;
  createdAt: string;
}

export interface BookmarkInput {
  readonly maamarId: string;
  readonly segIndex: number;
  readonly subIndex?: number | null;
  readonly titleHe?: string;
  readonly snippetHe?: string;
}

export interface SegmentNote {
  maamarId: string;
  segIndex: number;
  titleHe: string;
  text: string;
  updatedAt: string;
}

export interface Highlight {
  text: string;
  createdAt: string;
}

export interface LastRead {
  maamarId: string;
  segIndex: number;
  subIndex: number | null;
  titleHe: string;
  updatedAt: string;
}

export interface LastReadInput {
  readonly maamarId?: string | null;
  readonly segIndex?: number;
  readonly subIndex?: number | null;
  readonly titleHe?: string;
}

export interface StudyTableItemInput {
  readonly id: string;
  readonly kind: StudyTableItem["kind"];
  readonly maamarId: string;
  readonly segIndex: number;
  readonly titleHe: string;
  readonly textHe: string;
  readonly sourceRef?: string;
  readonly sourceRefHe?: string;
  readonly url?: string;
  readonly x?: number;
  readonly y?: number;
  readonly order?: number;
  readonly createdAt?: string;
}

export interface StudyExport {
  version: 1;
  exportedAt: string;
  learned: string[];
  bookmarks: Bookmark[];
  notes: Record<string, SegmentNote>;
  highlights: Record<string, Highlight[]>;
  chazarah?: ChazarahCard[];
  studyTable?: StudyTableItem[];
}

interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

const KEYS = {
  learned: "sm_learned_v1",
  bookmarks: "sm_bookmarks_v1",
  notes: "sm_notes_v1",
  highlights: "sm_highlights_v1",
  lastRead: "sm_last_read_v1",
  chazarah: "sm_chazarah_v1",
  studyTable: "sm_study_table_v1",
} as const;

function getStorage(): StorageLike | null {
  try {
    return (globalThis as { readonly localStorage?: StorageLike }).localStorage ?? null;
  } catch {
    return null;
  }
}

function readJson(key: string): unknown {
  try {
    const store = getStorage();
    if (!store) return null;
    const raw = store.getItem(key);
    return raw ? (JSON.parse(raw) as unknown) : null;
  } catch {
    return null;
  }
}

function writeJson(key: string, val: unknown): void {
  try {
    const store = getStorage();
    if (!store) return;
    store.setItem(key, JSON.stringify(val));
  } catch {
    // ignore quota / private-mode errors
  }
}

function isPlainRecord(val: unknown): val is Record<string, unknown> {
  return val !== null && typeof val === "object" && !Array.isArray(val);
}

export function getLearnedSet(): Set<string> {
  const arr = readJson(KEYS.learned);
  if (!Array.isArray(arr)) return new Set<string>();
  return new Set(arr.filter((item): item is string => typeof item === "string"));
}

export function isMaamarLearned(maamarId: string): boolean {
  return getLearnedSet().has(maamarId);
}

export function toggleMaamarLearned(maamarId: string): boolean {
  const set = getLearnedSet();
  if (set.has(maamarId)) set.delete(maamarId);
  else set.add(maamarId);
  writeJson(KEYS.learned, Array.from(set));
  return set.has(maamarId);
}

export function getBookmarks(): Bookmark[] {
  const arr = readJson(KEYS.bookmarks);
  return Array.isArray(arr) ? (arr as Bookmark[]) : [];
}

export function isSegmentBookmarked(
  maamarId: string,
  segIndex: number,
  subIndex: number | null = null,
): boolean {
  return getBookmarks().some(
    (b) => b.maamarId === maamarId && b.segIndex === segIndex && (b.subIndex ?? null) === (subIndex ?? null),
  );
}

export function toggleSegmentBookmark({
  maamarId,
  segIndex,
  subIndex = null,
  titleHe = "",
  snippetHe = "",
}: BookmarkInput): boolean {
  const list = getBookmarks();
  const idx = list.findIndex(
    (b) => b.maamarId === maamarId && b.segIndex === segIndex && (b.subIndex ?? null) === (subIndex ?? null),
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

export function getAllNotes(): Record<string, SegmentNote> {
  const obj = readJson(KEYS.notes);
  return isPlainRecord(obj) ? (obj as Record<string, SegmentNote>) : {};
}

export function getSegmentNote(maamarId: string, segIndex: number): SegmentNote | null {
  const notes = getAllNotes();
  return notes[`${maamarId}:${String(segIndex)}`] ?? null;
}

export function saveSegmentNote(
  maamarId: string,
  segIndex: number,
  text: string | null | undefined,
  titleHe = "",
): SegmentNote | null {
  const notes = getAllNotes();
  const key = `${maamarId}:${String(segIndex)}`;
  const trimmed = (text || "").trim();
  if (!trimmed) {
    Reflect.deleteProperty(notes, key);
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
  return notes[key] ?? null;
}

export function getAllHighlights(): Record<string, Highlight[]> {
  const obj = readJson(KEYS.highlights);
  return isPlainRecord(obj) ? (obj as Record<string, Highlight[]>) : {};
}

export function getSegmentHighlights(maamarId: string, segIndex: number): Highlight[] {
  const all = getAllHighlights();
  const entry = all[`${maamarId}:${String(segIndex)}`];
  return Array.isArray(entry) ? entry : [];
}

export function addSegmentHighlight(
  maamarId: string,
  segIndex: number,
  text: string | null | undefined,
): Highlight[] {
  const clean = (text || "").trim();
  if (!clean) return [];
  const all = getAllHighlights();
  const key = `${maamarId}:${String(segIndex)}`;
  const current = all[key];
  const list: Highlight[] = Array.isArray(current) ? current : [];
  if (!list.some((h) => h.text === clean)) {
    list.push({ text: clean, createdAt: new Date().toISOString() });
    all[key] = list;
    writeJson(KEYS.highlights, all);
  }
  return list;
}

export function removeSegmentHighlight(maamarId: string, segIndex: number, text: string): Highlight[] {
  const all = getAllHighlights();
  const key = `${maamarId}:${String(segIndex)}`;
  const current = all[key];
  const list: Highlight[] = Array.isArray(current) ? current : [];
  const next = list.filter((h) => h.text !== text);
  if (next.length > 0) all[key] = next;
  else Reflect.deleteProperty(all, key);
  writeJson(KEYS.highlights, all);
  return next;
}

function parseLastRead(raw: unknown): LastRead | null {
  if (!isPlainRecord(raw)) return null;
  const maamarId = raw["maamarId"];
  const segIndex = raw["segIndex"];
  if (typeof maamarId !== "string" || maamarId.trim() === "") return null;
  if (typeof segIndex !== "number" || !Number.isFinite(segIndex) || segIndex < 1) return null;
  const rawSub = raw["subIndex"];
  const subIndex =
    typeof rawSub === "number" && Number.isFinite(rawSub) ? Math.trunc(rawSub) : null;
  const titleHe = typeof raw["titleHe"] === "string" ? raw["titleHe"] : "";
  const updatedAt = typeof raw["updatedAt"] === "string" ? raw["updatedAt"] : "";
  return {
    maamarId,
    segIndex: Math.trunc(segIndex),
    subIndex,
    titleHe,
    updatedAt,
  };
}

export function getLastRead(): LastRead | null {
  return parseLastRead(readJson(KEYS.lastRead));
}

export function setLastRead({
  maamarId,
  segIndex = 1,
  subIndex = null,
  titleHe = "",
}: LastReadInput): void {
  if (!maamarId) return;
  writeJson(KEYS.lastRead, {
    maamarId,
    segIndex,
    subIndex,
    titleHe,
    updatedAt: new Date().toISOString(),
  });
}

export function getChazarahCards(): ChazarahCard[] {
  const arr = readJson(KEYS.chazarah);
  return Array.isArray(arr) ? (arr as ChazarahCard[]) : [];
}

export function upsertChazarahCards(newCards: readonly ChazarahCard[]): ChazarahCard[] {
  const incoming: readonly ChazarahCard[] = Array.isArray(newCards)
    ? (newCards as readonly ChazarahCard[])
    : [];
  if (incoming.length === 0) return getChazarahCards();
  const existing = getChazarahCards();
  const byId = new Map<string, ChazarahCard>(existing.map((c) => [c.cardId, c]));
  for (const card of incoming) {
    if (card.cardId && !byId.has(card.cardId)) {
      byId.set(card.cardId, card);
    }
  }
  const merged = Array.from(byId.values());
  writeJson(KEYS.chazarah, merged);
  return merged;
}

export function updateChazarahCard(updatedCard: ChazarahCard): ChazarahCard[] {
  if (!updatedCard.cardId) return getChazarahCards();
  const existing = getChazarahCards();
  const next = existing.map((c) => (c.cardId === updatedCard.cardId ? updatedCard : c));
  writeJson(KEYS.chazarah, next);
  return next;
}

export function removeChazarahCardsForMaamar(maamarId: string): ChazarahCard[] {
  const next = getChazarahCards().filter((c) => c.maamarId !== maamarId);
  writeJson(KEYS.chazarah, next);
  return next;
}

export function getStudyTableItems(): StudyTableItem[] {
  const arr = readJson(KEYS.studyTable);
  return Array.isArray(arr) ? (arr as StudyTableItem[]) : [];
}

export function addStudyTableItem(item: StudyTableItemInput): StudyTableItem[] {
  if (!item.id) return getStudyTableItems();
  const list = getStudyTableItems();
  if (list.some((x) => x.id === item.id)) return list;
  const idx = list.length;
  const col = idx % 3;
  const row = Math.floor(idx / 3);
  const enriched: StudyTableItem = {
    id: item.id,
    kind: item.kind,
    maamarId: item.maamarId,
    segIndex: item.segIndex,
    titleHe: item.titleHe,
    textHe: item.textHe,
    ...(item.sourceRef !== undefined ? { sourceRef: item.sourceRef } : {}),
    ...(item.sourceRefHe !== undefined ? { sourceRefHe: item.sourceRefHe } : {}),
    ...(item.url !== undefined ? { url: item.url } : {}),
    x: typeof item.x === "number" ? item.x : 740 - col * 300,
    y: typeof item.y === "number" ? item.y : 20 + row * 150,
    order: typeof item.order === "number" ? item.order : idx,
    createdAt: item.createdAt || new Date().toISOString(),
  };
  const next = [...list, enriched];
  writeJson(KEYS.studyTable, next);
  return next;
}

export function removeStudyTableItem(itemId: string): StudyTableItem[] {
  const next = getStudyTableItems()
    .filter((x) => x.id !== itemId)
    .map((x, idx) => ({ ...x, order: idx }));
  writeJson(KEYS.studyTable, next);
  return next;
}

export function moveStudyTableItemPosition(itemId: string, x: number, y: number): StudyTableItem[] {
  const clampedX = Math.max(0, Math.min(900, Math.round(x)));
  const clampedY = Math.max(0, Math.min(900, Math.round(y)));
  const next = getStudyTableItems().map((item) =>
    item.id === itemId ? { ...item, x: clampedX, y: clampedY } : item,
  );
  writeJson(KEYS.studyTable, next);
  return next;
}

export function reorderStudyTableItem(itemId: string, delta: number): StudyTableItem[] {
  const list = [...getStudyTableItems()].sort((a, b) => a.order - b.order);
  const idx = list.findIndex((x) => x.id === itemId);
  const targetIdx = idx + delta;
  if (idx < 0 || targetIdx < 0 || targetIdx >= list.length) return list;
  const [moved] = list.splice(idx, 1);
  if (moved === undefined) return list;
  list.splice(targetIdx, 0, moved);
  const next = list.map((x, i) => ({ ...x, order: i }));
  writeJson(KEYS.studyTable, next);
  return next;
}

export function clearStudyTable(): StudyTableItem[] {
  writeJson(KEYS.studyTable, []);
  return [];
}

export function exportStudyData(): string {
  const payload: StudyExport = {
    version: 1,
    exportedAt: new Date().toISOString(),
    learned: Array.from(getLearnedSet()),
    bookmarks: getBookmarks(),
    notes: getAllNotes(),
    highlights: getAllHighlights(),
    chazarah: getChazarahCards(),
    studyTable: getStudyTableItems(),
  };
  return JSON.stringify(payload, null, 2);
}

/** @throws {SyntaxError} on malformed JSON; `Error("Invalid study backup JSON")` on non-object roots. */
export function importStudyData(rawJson: string): void {
  const parsed: unknown = JSON.parse(rawJson);
  if (parsed === null || typeof parsed !== "object") {
    throw new Error("Invalid study backup JSON");
  }
  const obj = parsed as Record<string, unknown>;
  if (Array.isArray(obj["learned"])) writeJson(KEYS.learned, obj["learned"]);
  if (Array.isArray(obj["bookmarks"])) writeJson(KEYS.bookmarks, obj["bookmarks"]);
  if (obj["notes"] !== null && typeof obj["notes"] === "object") writeJson(KEYS.notes, obj["notes"]);
  if (obj["highlights"] !== null && typeof obj["highlights"] === "object") {
    writeJson(KEYS.highlights, obj["highlights"]);
  }
  if (Array.isArray(obj["chazarah"])) writeJson(KEYS.chazarah, obj["chazarah"]);
  if (Array.isArray(obj["studyTable"])) writeJson(KEYS.studyTable, obj["studyTable"]);
}
