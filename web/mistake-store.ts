/**
 * Client-side Mistake Reporting & Collection Store
 * Persisted in localStorage with AI-ready Markdown prompt and JSON export/import.
 * Zero-DOM ES module so it can be unit-tested directly under Node.js.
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

const STORAGE_KEY = "sm_mistakes_v1";

const FALLBACK_CATEGORY: MistakeCategory = {
  id: "other",
  labelHe: "ממשק / אחר",
  labelEn: "UI / Other",
};

export const MISTAKE_CATEGORIES: readonly MistakeCategory[] = [
  { id: "nikud", labelHe: "ניקוד", labelEn: "Nikud (Vocalization)" },
  { id: "rashei_tevos", labelHe: "ראשי תיבות", labelEn: "Abbreviation (Rashei Tevos)" },
  { id: "citation", labelHe: "מראה מקום / ציטוט", labelEn: "Citation / Source" },
  { id: "typo", labelHe: "טעות דפוס / צ״ל", labelEn: "Typo / Source Text" },
  { id: "gloss", labelHe: "ביאור / כותרת צד", labelEn: "Gloss / Margin Note" },
  { id: "parallel", labelHe: "עיון / הקבלה / מק״א", labelEn: "Parallel / Self-Reference" },
  { id: "punctuation", labelHe: "פיסוק / חלוקה", labelEn: "Punctuation / Split" },
  FALLBACK_CATEGORY,
];

export const VALID_MISTAKE_CATEGORY_IDS: ReadonlySet<string> = new Set<string>(
  MISTAKE_CATEGORIES.map((c) => c.id),
);

function coerceCategoryId(raw: string | undefined): MistakeCategoryId {
  return raw !== undefined && VALID_MISTAKE_CATEGORY_IDS.has(raw)
    ? (raw as MistakeCategoryId)
    : "other";
}

export function getMistakeCategoryLabel(id: string, lang: MistakeLang = "he"): string {
  const found = MISTAKE_CATEGORIES.find((c) => c.id === id) ?? FALLBACK_CATEGORY;
  return lang === "en" ? found.labelEn : found.labelHe;
}

function resolveStorage(storage?: MistakeStorage | null): MistakeStorage | null {
  if (storage) return storage;
  try {
    return (globalThis as { readonly localStorage?: MistakeStorage }).localStorage ?? null;
  } catch {
    return null;
  }
}

function readMistakesRaw(storage?: MistakeStorage | null): unknown[] {
  const store = resolveStorage(storage);
  if (!store) return [];
  try {
    const raw = store.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeMistakesRaw(list: readonly MistakeRecord[], storage?: MistakeStorage | null): void {
  const store = resolveStorage(storage);
  if (!store) return;
  try {
    store.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    // ignore quota / private-mode errors
  }
}

function generateMistakeId(): string {
  try {
    const cryptoObj = (globalThis as { readonly crypto?: { randomUUID?: () => string } }).crypto;
    if (cryptoObj && typeof cryptoObj.randomUUID === "function") {
      return `err-${cryptoObj.randomUUID()}`;
    }
  } catch {
    // fall back below
  }
  return `err-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function optTrimmedStr(val: unknown): string {
  if (val === null || val === undefined) return "";
  if (typeof val === "string") return val.trim();
  if (typeof val === "number" || typeof val === "boolean") return String(val).trim();
  return "";
}

function optNullableStr(val: unknown): string | null {
  const s = optTrimmedStr(val);
  return s || null;
}

function optPositiveInt(val: unknown): number | null {
  if (val === null || val === undefined || val === "") return null;
  const n = Number(val);
  return Number.isInteger(n) && n >= 1 ? n : null;
}

function optNonNegInt(val: unknown): number | null {
  if (val === null || val === undefined || val === "") return null;
  const n = Number(val);
  return Number.isInteger(n) && n >= 0 ? n : null;
}

function isPlainRecord(val: unknown): val is Record<string, unknown> {
  return val !== null && typeof val === "object" && !Array.isArray(val);
}

function normalizeLocation(loc: unknown): MistakeLocation {
  const src = isPlainRecord(loc) ? loc : {};
  return {
    view: optNullableStr(src["view"]) || "reader",
    urlPath: optNullableStr(src["urlPath"]),
    maamarId: optNullableStr(src["maamarId"]),
    maamarHeaderHe: optNullableStr(src["maamarHeaderHe"]),
    segIndex: optPositiveInt(src["segIndex"]),
    subIndex: optPositiveInt(src["subIndex"]),
    targetType: optNullableStr(src["targetType"]),
    targetId: optNullableStr(src["targetId"]),
    targetRef: optNullableStr(src["targetRef"]),
    targetSnippet: optNullableStr(src["targetSnippet"]),
    containerType: optNullableStr(src["containerType"]),
    charStart: optNonNegInt(src["charStart"]),
    charEnd: optNonNegInt(src["charEnd"]),
    rawCharStart: optNonNegInt(src["rawCharStart"]),
    rawCharEnd: optNonNegInt(src["rawCharEnd"]),
    occurrenceIndex: optPositiveInt(src["occurrenceIndex"]),
    occurrenceTotal: optPositiveInt(src["occurrenceTotal"]),
    prefix: optNullableStr(src["prefix"]),
    suffix: optNullableStr(src["suffix"]),
  };
}

const HEB_DIACRITICS_NO_MAQAF_RE = /[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]/;
const WORD_CHAR_RE = /[\u05D0-\u05EAA-Za-z0-9]/;
const SPACE_LIKE_RE = /[\s\u05BE\u05C0\u05C3\u05C6\-\u2013\u2014]/;

function buildNormWithMap(text: string | null | undefined): { norm: string; map: number[] } {
  const src = text || "";
  let norm = "";
  const map: number[] = [];
  let prevSpace = true;

  for (let i = 0; i < src.length; i++) {
    const ch = src[i] ?? "";
    if (HEB_DIACRITICS_NO_MAQAF_RE.test(ch)) continue;
    if (WORD_CHAR_RE.test(ch)) {
      norm += ch;
      map.push(i);
      prevSpace = false;
    } else if (SPACE_LIKE_RE.test(ch)) {
      if (!prevSpace) {
        norm += " ";
        map.push(i);
        prevSpace = true;
      }
    }
  }
  if (norm.endsWith(" ")) {
    norm = norm.slice(0, -1);
    map.pop();
  }
  return { norm, map };
}

function commonSuffixLen(a: string, b: string): number {
  const max = Math.min(a.length, b.length);
  let k = 0;
  while (k < max && a[a.length - 1 - k] === b[b.length - 1 - k]) {
    k++;
  }
  return k;
}

function commonPrefixLen(a: string, b: string): number {
  const max = Math.min(a.length, b.length);
  let k = 0;
  while (k < max && a[k] === b[k]) {
    k++;
  }
  return k;
}

export function locateSelectionInSource(
  sourceRaw: string,
  selectedText: string,
  options: LocateSourceOptions = {},
): LocateSourceResult | null {
  const { prefix = "", suffix = "", occurrenceIndex = null } = options;
  const rawStr = sourceRaw || "";
  if (!rawStr) return null;

  const { norm: normSrc, map } = buildNormWithMap(rawStr);
  const { norm: normSel } = buildNormWithMap(selectedText);
  if (!normSel || !normSrc) return null;

  const matches: number[] = [];
  let pos = 0;
  while (pos <= normSrc.length - normSel.length) {
    const idx = normSrc.indexOf(normSel, pos);
    if (idx < 0) break;
    matches.push(idx);
    pos = idx + Math.max(1, normSel.length);
  }
  if (matches.length === 0) return null;

  let chosenIdx = 0;
  if (matches.length > 1) {
    const normPrefix = buildNormWithMap(prefix).norm;
    const normSuffix = buildNormWithMap(suffix).norm;
    if (normPrefix || normSuffix) {
      let bestScore = -1;
      for (let i = 0; i < matches.length; i++) {
        const start = matches[i] ?? 0;
        const end = start + normSel.length;
        const beforeSlice = normSrc.slice(Math.max(0, start - normPrefix.length - 8), start).trimEnd();
        const afterSlice = normSrc.slice(end, end + normSuffix.length + 8).trimStart();
        const score =
          (normPrefix ? commonSuffixLen(beforeSlice, normPrefix) : 0) +
          (normSuffix ? commonPrefixLen(afterSlice, normSuffix) : 0);
        if (score > bestScore) {
          bestScore = score;
          chosenIdx = i;
        }
      }
      if (bestScore === 0 && occurrenceIndex !== null && occurrenceIndex >= 1 && occurrenceIndex <= matches.length) {
        chosenIdx = occurrenceIndex - 1;
      }
    } else if (occurrenceIndex !== null && occurrenceIndex >= 1 && occurrenceIndex <= matches.length) {
      chosenIdx = occurrenceIndex - 1;
    }
  }

  const normStart = matches[chosenIdx] ?? 0;
  const normEnd = normStart + normSel.length;
  const rawCharStart = map[normStart] ?? 0;
  const rawCharEnd = (map[normEnd - 1] ?? 0) + 1;
  return {
    rawCharStart,
    rawCharEnd,
    occurrenceIndex: chosenIdx + 1,
    occurrenceTotal: matches.length,
  };
}

function normalizeMistakeRecord(raw: unknown): MistakeRecord | null {
  if (!isPlainRecord(raw)) return null;
  const rawCat = optTrimmedStr(raw["category"]);
  const category = coerceCategoryId(rawCat);
  const now = new Date().toISOString();
  const createdAt = optNullableStr(raw["createdAt"]) || now;
  const updatedAt = optNullableStr(raw["updatedAt"]) || createdAt;
  return {
    id: optNullableStr(raw["id"]) || generateMistakeId(),
    category,
    selectedText: optTrimmedStr(raw["selectedText"]),
    context: optTrimmedStr(raw["context"]),
    location: normalizeLocation(raw["location"]),
    createdAt,
    updatedAt,
  };
}

export function getMistakes(storage?: MistakeStorage | null): MistakeRecord[] {
  const rawList = readMistakesRaw(storage);
  const normalized: MistakeRecord[] = [];
  for (const item of rawList) {
    const rec = normalizeMistakeRecord(item);
    if (rec !== null) normalized.push(rec);
  }
  return normalized;
}

export function getMistakeCount(storage?: MistakeStorage | null): number {
  return getMistakes(storage).length;
}

export function getSegmentMistakeCount(
  maamarId: string,
  segIndex: number,
  storage?: MistakeStorage | null,
): number {
  const mid = optNullableStr(maamarId);
  const seg = optPositiveInt(segIndex);
  if (!mid || seg === null) return 0;
  let count = 0;
  for (const m of getMistakes(storage)) {
    if (m.location.maamarId === mid && m.location.segIndex === seg) {
      count++;
    }
  }
  return count;
}

export function addMistake(input: MistakeInput = {}, storage?: MistakeStorage | null): MistakeRecord {
  const { category, context = "", selectedText = "", location = {} } = input;
  const cat = coerceCategoryId(category);
  const now = new Date().toISOString();
  const record: MistakeRecord = {
    id: generateMistakeId(),
    category: cat,
    selectedText: optTrimmedStr(selectedText),
    context: optTrimmedStr(context),
    location: normalizeLocation(location),
    createdAt: now,
    updatedAt: now,
  };
  const list = getMistakes(storage);
  list.unshift(record);
  writeMistakesRaw(list, storage);
  return record;
}

export function updateMistake(
  id: string,
  patch: MistakeUpdate = {},
  storage?: MistakeStorage | null,
): MistakeRecord | null {
  const { category, context, selectedText } = patch;
  const targetId = optNullableStr(id);
  if (!targetId) return null;
  const list = getMistakes(storage);
  const idx = list.findIndex((m) => m.id === targetId);
  if (idx < 0) return null;
  const existing = list[idx];
  if (!existing) return null;
  const updated: MistakeRecord = {
    ...existing,
    category: category !== undefined ? coerceCategoryId(category) : existing.category,
    selectedText: selectedText !== undefined ? optTrimmedStr(selectedText) : existing.selectedText,
    context: context !== undefined ? optTrimmedStr(context) : existing.context,
    updatedAt: new Date().toISOString(),
  };
  list[idx] = updated;
  writeMistakesRaw(list, storage);
  return updated;
}

export function removeMistake(id: string, storage?: MistakeStorage | null): MistakeRecord[] {
  const targetId = optNullableStr(id);
  const list = getMistakes(storage).filter((m) => m.id !== targetId);
  writeMistakesRaw(list, storage);
  return list;
}

export function clearMistakes(storage?: MistakeStorage | null): void {
  writeMistakesRaw([], storage);
}

function escapeInlineCode(text: string): string {
  const s = text || "";
  if (!s.includes("`")) return `\`${s}\``;
  let longest = 1;
  for (const match of s.matchAll(/`+/g)) {
    if (match[0].length > longest) longest = match[0].length;
  }
  const fence = "`".repeat(longest + 1);
  const padded = s.startsWith("`") || s.endsWith("`") ? ` ${s} ` : s;
  return `${fence}${padded}${fence}`;
}

export function formatMistakesForPrompt(mistakes: readonly MistakeRecord[]): string {
  const items: readonly MistakeRecord[] = Array.isArray(mistakes)
    ? (mistakes as readonly MistakeRecord[])
    : [];
  if (items.length === 0) return "";

  const header = `Please fix the following reported mistakes in Shem MiShmuel (${String(items.length)} ${items.length === 1 ? "item" : "items"}):`;
  const protocol = [
    "",
    "Systemic Root-Cause & Process-Audit Protocol:",
    "- Diagnose the generic systemic root cause across pipeline/SQLite/UI layers before fixing individual shards (never apply one-off band-aids).",
    "- Run `uv run python scripts/ingest_user_report.py --audit-process` to quantify all sibling defects across the corpus.",
    "- Brainstorm creative ways to generalize and improve these fixes across the entire corpus, and implement them in `pipeline/` and `scripts/`.",
    "- Look for opportunities to use Adaptive Learning to automatically detect and fix similar mistakes in the future.",
    "- Update `docs/reports/sefaria-improvement-opportunities.md` with any newly uncovered Sefaria/data/taxonomy/missing-work gaps.",
    "- Feed verified patterns into `AdaptiveLearningStore` (`local_db/pipeline_learning.json`) and never-forget canaries (`--verify-canaries`), and keep code/docs commits separate from `data/` commits.",
  ];
  const lines = [header, ...protocol, ""];

  items.forEach((rawItem, idx) => {
    const m = normalizeMistakeRecord(rawItem) ?? rawItem;
    const loc = m.location;
    let locSummary: string;
    if (loc.maamarId) {
      locSummary = `\`${loc.maamarId}\``;
      if (loc.segIndex !== null) {
        locSummary += ` · Segment ${String(loc.segIndex)}`;
        if (loc.subIndex !== null) {
          locSummary += `.${String(loc.subIndex)}`;
        }
      }
      if (loc.maamarHeaderHe) {
        locSummary += ` (${loc.maamarHeaderHe})`;
      }
    } else {
      locSummary = `View: \`${loc.view || "reader"}\``;
    }

    lines.push(`${String(idx + 1)}. **[${m.category}]** ${locSummary}`);

    if (loc.urlPath) {
      lines.push(`   - URL: \`${loc.urlPath}\``);
    }
    if (
      Boolean(loc.targetType) ||
      Boolean(loc.targetId) ||
      Boolean(loc.targetRef) ||
      Boolean(loc.targetSnippet) ||
      Boolean(loc.containerType) ||
      (loc.charStart !== null && loc.charEnd !== null) ||
      (loc.rawCharStart !== null && loc.rawCharEnd !== null) ||
      (loc.occurrenceIndex !== null && loc.occurrenceTotal !== null)
    ) {
      const targetParts: string[] = [];
      targetParts.push(`\`${loc.targetType || "item"}\``);
      if (loc.containerType) targetParts.push(`container=\`${loc.containerType}\``);
      if (loc.charStart !== null && loc.charEnd !== null) {
        targetParts.push(`offset=\`${String(loc.charStart)}–${String(loc.charEnd)}\``);
      }
      if (loc.rawCharStart !== null && loc.rawCharEnd !== null) {
        targetParts.push(`raw=\`${String(loc.rawCharStart)}–${String(loc.rawCharEnd)}\``);
      }
      if (loc.occurrenceIndex !== null && loc.occurrenceTotal !== null) {
        targetParts.push(`match=\`${String(loc.occurrenceIndex)}/${String(loc.occurrenceTotal)}\``);
      }
      if (loc.targetId) targetParts.push(`id=\`${loc.targetId}\``);
      if (loc.targetRef) targetParts.push(`ref=\`${loc.targetRef}\``);
      if (loc.targetSnippet) targetParts.push(`current=${JSON.stringify(loc.targetSnippet)}`);
      lines.push(`   - Target: ${targetParts.join(" · ")}`);
    }
    if (m.selectedText) {
      let aroundSuffix = "";
      if (loc.prefix || loc.suffix) {
        const pre = loc.prefix ? `…${loc.prefix}` : "";
        const suf = loc.suffix ? `${loc.suffix}…` : "";
        aroundSuffix = ` (around: ${escapeInlineCode(`${pre}[${m.selectedText}]${suf}`)})`;
      }
      lines.push(`   - Selected text: ${escapeInlineCode(m.selectedText)}${aroundSuffix}`);
    }
    if (m.context) {
      // `[\r\n]+` (not `\r?\n+`) so CRLF blank lines collapse to one space instead of two.
      lines.push(`   - Context: ${m.context.replace(/[\r\n]+/g, " ")}`);
    }
  });

  return lines.join("\n");
}

export function exportMistakesJson(mistakes: readonly MistakeRecord[]): string {
  const list: MistakeRecord[] = [];
  if (Array.isArray(mistakes)) {
    for (const m of mistakes) {
      const rec = normalizeMistakeRecord(m);
      if (rec !== null) list.push(rec);
    }
  }
  const payload: MistakesExport = {
    version: 1,
    exportedAt: new Date().toISOString(),
    count: list.length,
    mistakes: list,
  };
  return JSON.stringify(payload, null, 2);
}

/** @throws {Error} `"Invalid mistakes JSON"` on malformed payloads. */
export function importMistakesJson(
  rawJson: string,
  options: ImportOptions = {},
  storage?: MistakeStorage | null,
): ImportResult {
  const { merge = true } = options;
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawJson);
  } catch {
    throw new Error("Invalid mistakes JSON");
  }

  let rawItems: unknown[];
  if (Array.isArray(parsed)) {
    rawItems = parsed;
  } else if (isPlainRecord(parsed) && Array.isArray(parsed["mistakes"])) {
    rawItems = parsed["mistakes"];
  } else {
    throw new Error("Invalid mistakes JSON");
  }

  const incoming: MistakeRecord[] = [];
  for (const raw of rawItems) {
    if (!isPlainRecord(raw)) {
      throw new Error("Invalid mistakes JSON");
    }
    const rec = normalizeMistakeRecord(raw);
    if (rec !== null) incoming.push(rec);
  }

  let nextList: MistakeRecord[];
  if (merge) {
    const byId = new Map<string, MistakeRecord>();
    for (const existing of getMistakes(storage)) {
      byId.set(existing.id, existing);
    }
    for (const item of incoming) {
      byId.set(item.id, item);
    }
    nextList = Array.from(byId.values()).sort((a, b) =>
      (b.createdAt || "").localeCompare(a.createdAt || ""),
    );
  } else {
    nextList = incoming.sort((a, b) => (b.createdAt || "").localeCompare(a.createdAt || ""));
  }

  writeMistakesRaw(nextList, storage);
  return { imported: incoming.length, total: nextList.length };
}
