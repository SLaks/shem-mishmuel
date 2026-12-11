/**
 * Type declarations for `mistake-store.js` (zero-DOM ES module persisted in
 * `localStorage` under `sm_mistakes_v1`).
 */

export type MistakeCategoryId =
  | "nikud"
  | "rashei_tevos"
  | "citation"
  | "typo"
  | "gloss"
  | "parallel"
  | "punctuation"
  | "other";

export type MistakeLang = "he" | "en";

export interface MistakeCategory {
  readonly id: MistakeCategoryId;
  readonly labelHe: string;
  readonly labelEn: string;
}

/** Minimal `Storage` subset used by the store (DOM `localStorage` satisfies it). */
export interface MistakeStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export interface MistakeLocation {
  view: string;
  urlPath: string | null;
  maamarId: string | null;
  maamarHeaderHe: string | null;
  segIndex: number | null;
  subIndex: number | null;
  targetType: string | null;
  targetId: string | null;
  targetRef: string | null;
  targetSnippet: string | null;
  containerType: string | null;
  charStart: number | null;
  charEnd: number | null;
  rawCharStart: number | null;
  rawCharEnd: number | null;
  occurrenceIndex: number | null;
  occurrenceTotal: number | null;
  prefix: string | null;
  suffix: string | null;
}

export interface LocateSourceOptions {
  readonly prefix?: string | null;
  readonly suffix?: string | null;
  readonly occurrenceIndex?: number | null;
}

export interface LocateSourceResult {
  rawCharStart: number;
  rawCharEnd: number;
  occurrenceIndex: number;
  occurrenceTotal: number;
}

export interface MistakeRecord {
  id: string;
  category: MistakeCategoryId;
  selectedText: string;
  context: string;
  location: MistakeLocation;
  createdAt: string;
  updatedAt: string;
}

/** Unknown categories are coerced to `"other"`; blank strings become `null`. */
export interface MistakeInput {
  readonly category?: string;
  readonly context?: string;
  readonly selectedText?: string;
  readonly location?: Readonly<Partial<MistakeLocation>>;
}

export type MistakeUpdate = Omit<MistakeInput, "location">;

export interface MistakesExport {
  version: 1;
  exportedAt: string;
  count: number;
  mistakes: MistakeRecord[];
}

export interface ImportOptions {
  readonly merge?: boolean;
}

export interface ImportResult {
  imported: number;
  total: number;
}

export const MISTAKE_CATEGORIES: readonly MistakeCategory[];
export const VALID_MISTAKE_CATEGORY_IDS: ReadonlySet<string>;

export function getMistakeCategoryLabel(id: string, lang?: MistakeLang): string;
export function getMistakes(storage?: MistakeStorage | null): MistakeRecord[];
export function getMistakeCount(storage?: MistakeStorage | null): number;
export function getSegmentMistakeCount(
  maamarId: string,
  segIndex: number,
  storage?: MistakeStorage | null,
): number;
export function addMistake(input?: MistakeInput, storage?: MistakeStorage | null): MistakeRecord;
export function updateMistake(
  id: string,
  patch?: MistakeUpdate,
  storage?: MistakeStorage | null,
): MistakeRecord | null;
export function removeMistake(id: string, storage?: MistakeStorage | null): MistakeRecord[];
export function clearMistakes(storage?: MistakeStorage | null): void;
export function formatMistakesForPrompt(mistakes: readonly MistakeRecord[]): string;
export function locateSelectionInSource(
  sourceRaw: string,
  selectedText: string,
  options?: LocateSourceOptions,
): LocateSourceResult | null;
export function exportMistakesJson(mistakes: readonly MistakeRecord[]): string;
/** @throws {Error} `"Invalid mistakes JSON"` on malformed payloads. */
export function importMistakesJson(
  rawJson: string,
  options?: ImportOptions,
  storage?: MistakeStorage | null,
): ImportResult;
