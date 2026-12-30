/**
 * Canonical Single Source of Truth (SSOT) for Hebrew diacritic/cantillation
 * detection, stripping, presentation-form normalization, quote/final-letter
 * folding, Rabbinic proclitic validation, raw-to-pointed character offset
 * alignment, and zero-DOM record/string primitives.
 *
 * Pure TypeScript, zero DOM/React dependencies, compatible with both Node
 * native TypeScript stripping (`tsconfig.json` `module: "nodenext"`) and Vite
 * bundling (`tsconfig.web.json`).
 *
 * Two deliberately distinct diacritic-stripping primitives (mirroring
 * `scripts/smlib/hebrew_text.py`):
 *   - `stripNikud(text)` removes combining nikud & cantillation marks while
 *     preserving 1:1 base consonant UTF-16 length (no NFKC `ﭏ -> אל` expansion
 *     and no zero-width removal). Required whenever raw character offsets must
 *     remain aligned 1:1 with unpointed base consonants.
 *   - `stripHebrewDiacritics(text)` decomposes Hebrew Alphabetic Presentation
 *     Forms (`U+FB1D..U+FB4F`, e.g. `ﭏ`, `שׁ`) via NFKC, removes zero-width /
 *     BiDi control marks, and strips nikud/cantillation while preserving
 *     Masoretic structural separators (`U+05BE` maqaf, `U+05C0` paseq,
 *     `U+05C3` sof pasuq, `U+05C6` nun hafukha). Use for search, lexical
 *     comparison, and token diffing.
 */

import lexicon from "./matching-lexicon.json" with { type: "json" };

/**
 * Regex character-class body (without outer `[...]`) matching every combining
 * Hebrew vowel point and cantillation mark in `U+0591..U+05C7` while explicitly
 * excluding Masoretic punctuation separators:
 *   - `U+05BE` maqaf (`־`)
 *   - `U+05C0` paseq (`׀`)
 *   - `U+05C3` sof pasuq (`׃`)
 *   - `U+05C6` nun hafukha (`׆`)
 */
export const HEBREW_COMBINING_MARK_CLASS_SOURCE =
  "\\u0591-\\u05BD\\u05BF\\u05C1\\u05C2\\u05C4\\u05C5\\u05C7";

/** Non-global regex detecting at least one Hebrew combining nikud/cantillation mark. */
export const HEBREW_COMBINING_MARK_CHAR_RE =
  /[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]/;

const HEBREW_COMBINING_MARKS_GLOBAL_RE =
  /[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]/g;

/** Hebrew Alphabetic Presentation Forms (`U+FB1D..U+FB4F`, e.g., `ﭏ`, `שׁ`, `שׂ`). */
export const HEBREW_PRESENTATION_FORMS_RE = /[\uFB1D-\uFB4F]/;

/** Zero-width and BiDi formatting control characters (`ZWSP..RLM`, `LRE..RLO`, `WJ`, `LRI..PDI`, `BOM`). */
export const ZERO_WIDTH_BIDI_RE =
  /[\u200B-\u200F\u202A-\u202E\u2060\u2066-\u2069\uFEFF]/g;

/** Masoretic non-mark word/verse separators (`U+05BE` maqaf, `U+05C0` paseq, `U+05C3` sof pasuq, `U+05C6` nun hafukha). */
export const MASORETIC_SEPARATORS_RE = /[\u05BE\u05C0\u05C3\u05C6]/g;

/** Masoretic separators plus typographic en/em dashes (`–`, `—`). */
export const MASORETIC_AND_DASH_SEPARATORS_RE =
  /[\u05BE\u05C0\u05C3\u05C6\u2013\u2014]/g;

const HEBREW_LETTER_GLOBAL_RE = /[\u05D0-\u05EA]/g;

/** Internal `ו`/`י` matres lectionis between Hebrew consonants (ktiv malei/chaser skeleton). */
export const INTERNAL_VAV_YOD_RE = /(?<=[\u05D0-\u05EA])[וי]+(?=[\u05D0-\u05EA])/g;

export const FINAL_LETTER_MAP: Readonly<Record<string, string>> = lexicon.final_letters;

export const SINGLE_PROCLITICS: ReadonlySet<string> = new Set(lexicon.proclitics.single);
export const DOUBLE_PROCLITICS: ReadonlySet<string> = new Set(lexicon.proclitics.double);
export const TRIPLE_PROCLITICS: ReadonlySet<string> = new Set(lexicon.proclitics.triple);

/**
 * Fast O(1) UTF-16 code-unit check for combining Hebrew vowel points and
 * cantillation marks (`0x0591..0x05C7` excluding `0x05BE`, `0x05C0`, `0x05C3`, `0x05C6`).
 */
export function isHebrewCombiningMarkCode(code: number): boolean {
  return (
    code >= 0x0591 &&
    code <= 0x05c7 &&
    code !== 0x05be &&
    code !== 0x05c0 &&
    code !== 0x05c3 &&
    code !== 0x05c6
  );
}

/** Return true when the first UTF-16 code unit of `ch` is a combining Hebrew nikud/cantillation mark. */
export function isHebrewCombiningMark(ch: string): boolean {
  return ch.length > 0 && isHebrewCombiningMarkCode(ch.charCodeAt(0));
}

/** Return true when `text` contains at least one combining Hebrew nikud/cantillation mark (maqaf excluded). */
export function hasHebrewCombiningMarks(text: string | null | undefined): boolean {
  return Boolean(text) && HEBREW_COMBINING_MARK_CHAR_RE.test(text ?? "");
}

/**
 * Strip combining Hebrew nikud and cantillation marks while preserving maqaf (`U+05BE`)
 * and maintaining 1:1 base character UTF-16 codepoint correspondence (no NFKC expansion).
 */
export function stripNikud(text: string | null | undefined): string {
  if (!text) return "";
  return text.replace(HEBREW_COMBINING_MARKS_GLOBAL_RE, "");
}

/**
 * Decompose Hebrew presentation forms (`U+FB1D..U+FB4F`) via NFKC when present,
 * strip zero-width/BiDi controls, and remove combining nikud/cantillation marks
 * while preserving maqaf (`U+05BE`), paseq (`U+05C0`), sof pasuq (`U+05C3`), and nun hafukha (`U+05C6`).
 */
export function stripHebrewDiacritics(text: string | null | undefined): string {
  if (!text) return "";
  const base = HEBREW_PRESENTATION_FORMS_RE.test(text) ? text.normalize("NFKC") : text;
  return base.replace(ZERO_WIDTH_BIDI_RE, "").replace(HEBREW_COMBINING_MARKS_GLOBAL_RE, "");
}

/** Normalize Hebrew gershayim/geresh and typographic quotes to ASCII `"` and `'`. */
export function normalizeHebrewQuotes(text: string | null | undefined): string {
  if (!text) return "";
  return text
    .replace(/[\u05F4\u201C\u201D\u201E\u201F]/g, '"')
    .replace(/[\u05F3\u2018\u2019`]/g, "'")
    .replace(/''/g, '"');
}

/** Fold Hebrew final letters (`ךםןףץ`) into their medial forms (`כמנפצ`). */
export function foldFinalHebrewLetters(text: string | null | undefined): string {
  if (!text) return "";
  return text.replace(/[ךםןףץ]/g, (ch) => FINAL_LETTER_MAP[ch] ?? ch);
}

/** Return true when `prefix` is empty or a valid 1-3 letter Hebrew/Aramaic proclitic stack. */
export function isValidProcliticPrefix(prefix: string): boolean {
  if (prefix.length === 0) return true;
  if (prefix.length === 1) return SINGLE_PROCLITICS.has(prefix);
  if (prefix.length === 2) return DOUBLE_PROCLITICS.has(prefix);
  if (prefix.length === 3) return TRIPLE_PROCLITICS.has(prefix);
  return false;
}

/** Count Hebrew consonant letters (`א-ת`) in `token`. */
export function countHebrewLetters(token: string): number {
  const matches = token.match(HEBREW_LETTER_GLOBAL_RE);
  return matches !== null ? matches.length : 0;
}

/** Extract pure Hebrew consonants (`א-ת`), decomposing presentation forms (`U+FB1D..U+FB4F`) first. */
export function extractHebrewConsonants(text: string | null | undefined): string {
  if (!text) return "";
  const base = HEBREW_PRESENTATION_FORMS_RE.test(text) ? text.normalize("NFKC") : text;
  return base.replace(/[^\u05D0-\u05EA]+/g, "");
}

/**
 * Ktiv malei/chaser tolerant skeleton: folds final letters (unless `foldFinals: false`)
 * and strips internal `ו` and `י` on consonantal tokens of length >= 3 while keeping
 * initial/final matres lectionis.
 */
export function hebrewConsonantSkeleton(
  word: string,
  options?: { readonly foldFinals?: boolean | undefined },
): string {
  const base = options?.foldFinals === false ? word : foldFinalHebrewLetters(word);
  if (base.length < 3 || !/[\u05D0-\u05EA]/.test(base)) return base;
  return base.replace(INTERNAL_VAV_YOD_RE, "");
}

/**
 * Align every character index in `raw` (`0..raw.length`) to its starting index
 * in `pointed` (`source_nikud`), preserving maqaf (`U+05BE`) as structural text
 * and advancing end boundaries past trailing combining marks on the preceding consonant.
 */
export function buildRawToPointedMap(raw: string, pointed: string): readonly number[] {
  const rawLen = raw.length;
  const pointedLen = pointed.length;
  const map = new Array<number>(rawLen + 1);
  if (raw === pointed) {
    for (let i = 0; i <= rawLen; i++) {
      map[i] = i;
    }
    return map;
  }
  let pIdx = 0;
  for (let rIdx = 0; rIdx < rawLen; rIdx++) {
    map[rIdx] = pIdx;
    if (isHebrewCombiningMarkCode(raw.charCodeAt(rIdx))) {
      continue;
    }
    while (pIdx < pointedLen && isHebrewCombiningMarkCode(pointed.charCodeAt(pIdx))) {
      pIdx++;
    }
    if (pIdx < pointedLen) pIdx++;
    while (pIdx < pointedLen && isHebrewCombiningMarkCode(pointed.charCodeAt(pIdx))) {
      pIdx++;
    }
  }
  map[rawLen] = pointedLen;
  return map;
}

/** Count shared leading characters between `a` and `b` (for context disambiguation). */
export function commonPrefixLen(a: string, b: string): number {
  const len = Math.min(a.length, b.length);
  let score = 0;
  for (let i = 0; i < len; i++) {
    if (a[i] !== b[i]) break;
    score++;
  }
  return score;
}

/** Count shared trailing characters between `a` and `b` (for context disambiguation). */
export function commonSuffixLen(a: string, b: string): number {
  const len = Math.min(a.length, b.length);
  let score = 0;
  for (let i = 1; i <= len; i++) {
    if (a[a.length - i] !== b[b.length - i]) break;
    score++;
  }
  return score;
}

/** Escape regex metacharacters in a literal string. */
export function escapeRegExp(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Clamp numeric `value` into `[min, max]`. */
export function clampNumber(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

/** Narrow an `unknown` JSON value to a non-null, non-array object record. */
export function isPlainRecord(val: unknown): val is Record<string, unknown> {
  return typeof val === "object" && val !== null && !Array.isArray(val);
}

/** Read the first non-empty trimmed string property among `keys` from `obj`, or `fallback` (`""`). */
export function readRecordString(
  obj: Readonly<Record<string, unknown>>,
  keys: readonly string[],
  fallback = "",
): string {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim() !== "") return v.trim();
  }
  return fallback;
}

/** Read the first finite number property among `keys` from `obj` truncated to an integer, or `undefined`. */
export function readRecordInt(
  obj: Readonly<Record<string, unknown>>,
  keys: readonly string[],
): number | undefined {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "number" && Number.isFinite(v)) return Math.trunc(v);
  }
  return undefined;
}

/** Read the first non-empty trimmed string or finite number (coerced via `String`) among `keys`, or `fallback`. */
export function readRecordStringOrNumber(
  obj: Readonly<Record<string, unknown>>,
  keys: readonly string[],
  fallback = "",
): string {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim() !== "") return v.trim();
    if (typeof v === "number" && Number.isFinite(v)) return String(v);
  }
  return fallback;
}

export interface SegmentTextLike {
  readonly source_raw: string;
  readonly source_nikud?: string | null | undefined;
}

/**
 * Return `source_nikud` when `showNikud` is enabled and non-empty, otherwise `source_raw`.
 */
export function getDisplaySegmentText(
  segment: SegmentTextLike | null | undefined,
  showNikud = true,
): string {
  if (!segment) return "";
  if (showNikud && typeof segment.source_nikud === "string" && segment.source_nikud !== "") {
    return segment.source_nikud;
  }
  return segment.source_raw;
}
