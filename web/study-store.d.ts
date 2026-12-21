/**
 * Type declarations for `study-store.js` (learned / bookmarks / notes /
 * highlights / last-read tracker persisted in global `localStorage`).
 */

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

import type { ChazarahCard, StudyTableItem } from "./src/lib/chazarahAndTable.ts";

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

export function getLearnedSet(): Set<string>;
export function isMaamarLearned(maamarId: string): boolean;
export function toggleMaamarLearned(maamarId: string): boolean;
export function getBookmarks(): Bookmark[];
export function isSegmentBookmarked(maamarId: string, segIndex: number, subIndex?: number | null): boolean;
export function toggleSegmentBookmark(input: BookmarkInput): boolean;
export function getAllNotes(): Record<string, SegmentNote>;
export function getSegmentNote(maamarId: string, segIndex: number): SegmentNote | null;
export function saveSegmentNote(
  maamarId: string,
  segIndex: number,
  text: string | null | undefined,
  titleHe?: string,
): SegmentNote | null;
export function getAllHighlights(): Record<string, Highlight[]>;
export function getSegmentHighlights(maamarId: string, segIndex: number): Highlight[];
export function addSegmentHighlight(maamarId: string, segIndex: number, text: string | null | undefined): Highlight[];
export function removeSegmentHighlight(maamarId: string, segIndex: number, text: string): Highlight[];
export function getLastRead(): LastRead | null;
export function setLastRead(input: LastReadInput): void;
export function getChazarahCards(): ChazarahCard[];
export function upsertChazarahCards(newCards: readonly ChazarahCard[]): ChazarahCard[];
export function updateChazarahCard(updatedCard: ChazarahCard): ChazarahCard[];
export function removeChazarahCardsForMaamar(maamarId: string): ChazarahCard[];
export function getStudyTableItems(): StudyTableItem[];
export function addStudyTableItem(item: StudyTableItemInput): StudyTableItem[];
export function removeStudyTableItem(itemId: string): StudyTableItem[];
export function moveStudyTableItemPosition(itemId: string, x: number, y: number): StudyTableItem[];
export function reorderStudyTableItem(itemId: string, delta: number): StudyTableItem[];
export function clearStudyTable(): StudyTableItem[];
export function exportStudyData(): string;
/** @throws {SyntaxError} on malformed JSON; `Error("Invalid study backup JSON")` on non-object roots. */
export function importStudyData(rawJson: string): void;
