/**
 * 5-Level Reading Lens, Inline Subheading & Apparatus Gating, Consonant-Locked
 * Discourse-Pivot Detector, Objective Lashon Difficulty Profiler, and
 * Deterministic Note-to-Note Pointer Deduplicator.
 *
 * Pure, zero-DOM TypeScript engine for the Shem MiShmuel interactive reader.
 */

import type {
  Citation,
  Maamar,
  Parallel,
  RasheiTevosSpan,
  Segment,
  SelfRef,
  StudyMode,
  SubSegment,
  TermGloss,
  TocMaamarStats,
  TypoCorrectionSpan,
} from "../types/corpus.ts";
import { intToGematria } from "../utils/format.ts";
import {
  countHebrewLetters,
  HEBREW_DIACRITICS_NO_MAQAF_RE,
  normalizeHebrewQuotes,
  stripHebrewDiacritics,
} from "./diyukDiff.ts";

/* --------------------------------------------------------------------------
   1. 5-Level Reading Lens Model & Backward-Compatible URL / Mode Mapping
   -------------------------------------------------------------------------- */

export type ReadingLensLevel = 0 | 1 | 2 | 3 | 4;

export type ReadingLensId =
  | "daf_naki"
  | "biur"
  | "makor_tziyun"
  | "beit_midrash"
  | "critical";

export interface ReadingLensStopMeta {
  readonly level: ReadingLensLevel;
  readonly id: ReadingLensId;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly shortDescHe: string;
  readonly shortDescEn: string;
}

export const DEFAULT_READING_LENS: ReadingLensLevel = 3;

export const READING_LENS_STOPS: readonly ReadingLensStopMeta[] = [
  {
    level: 0,
    id: "daf_naki",
    labelHe: "דף נקי",
    labelEn: "Clean Page",
    shortDescHe: "לשון הקודש המקורית ללא שכבות ביאור וציונים",
    shortDescEn: "Uncluttered primary text without apparatus overlays",
  },
  {
    level: 1,
    id: "biur",
    labelHe: "ביאור",
    labelEn: "Biur",
    shortDescHe: "ניקוד, פיסוק, ראשי תיבות, ביאורי מילים וכותרות משנה",
    shortDescEn: "Vocalization, punctuation, abbreviations, glosses, and inline subheadings",
  },
  {
    level: 2,
    id: "makor_tziyun",
    labelHe: "מקור וציון",
    labelEn: "Sources",
    shortDescHe: "ביאור בתוספת מראי מקומות ומקורות ראשוניים בגוף המאמר",
    shortDescEn: "Biur plus primary citations and Marei Mekomos",
  },
  {
    level: 3,
    id: "beit_midrash",
    labelHe: "בית מדרש",
    labelEn: "Beit Midrash",
    shortDescHe: "עיונים, עיין עוד, קישורים פנימיים, מפרשים ועדי נוסח",
    shortDescEn: "Full study desk with Iyunim, Ayen Od, backlinks, and expounders",
  },
  {
    level: 4,
    id: "critical",
    labelHe: "מדעי / ביקורתי",
    labelEn: "Critical",
    shortDescHe: "תיקוני דפוס (צ״ל), בדיקת דיוקים, השוואת לשון וחותם אימות",
    shortDescEn: "Diplomatic print notes, diyuk audit, word-level diff, and verification seal",
  },
];

const LENS_ID_TO_LEVEL: Readonly<Record<ReadingLensId, ReadingLensLevel>> = {
  daf_naki: 0,
  biur: 1,
  makor_tziyun: 2,
  beit_midrash: 3,
  critical: 4,
};

export interface ReadingLensOverrides {
  /** User override for inline `step_he` subheadings (defaults to `true` whenever `lens >= 1`). */
  readonly showInlineSubheadings?: boolean | undefined;
  /** Optional explicit nikud toggle override (otherwise `lens >= 1`). */
  readonly showNikud?: boolean | undefined;
  /** Optional explicit modern punctuation toggle override (otherwise `lens >= 1`). */
  readonly showPunct?: boolean | undefined;
  /** Reversible consonant-locked bold discourse-pivot X-ray overlay. */
  readonly showDiscoursePivots?: boolean | undefined;
  /** Orthogonal Kinyan active-recall veil flag. */
  readonly kinyan?: boolean | undefined;
}

export interface ReadingLensCapabilities {
  readonly lens: ReadingLensLevel;
  readonly lensId: ReadingLensId;
  readonly kinyan: boolean;
  readonly showNikud: boolean;
  readonly showPunct: boolean;
  readonly showRasheiTevos: boolean;
  readonly showGlosses: boolean;
  /** ON by default whenever `lens >= 1` unless `overrides.showInlineSubheadings === false`. */
  readonly showInlineSubheadings: boolean;
  readonly showDiscoursePivots: boolean;
  readonly showCitations: boolean;
  readonly showParallels: boolean;
  readonly showSelfRefs: boolean;
  readonly showBacklinks: boolean;
  readonly showExpoundersAndWitnesses: boolean;
  readonly showTypos: boolean;
  readonly showDiyukCheck: boolean;
  readonly showWordDiff: boolean;
  readonly showAuditSeal: boolean;
}

const DEFAULT_LENS_META: ReadingLensStopMeta = {
  level: 3,
  id: "beit_midrash",
  labelHe: "בית מדרש",
  labelEn: "Beit Midrash",
  shortDescHe: "עיונים, עיין עוד, קישורים פנימיים, מפרשים ועדי נוסח",
  shortDescEn: "Full study desk with Iyunim, Ayen Od, backlinks, and expounders",
};

export function getReadingLensMeta(lens: ReadingLensLevel): ReadingLensStopMeta {
  return READING_LENS_STOPS[lens] ?? DEFAULT_LENS_META;
}

export function readingLensIdFromLevel(lens: ReadingLensLevel): ReadingLensId {
  return getReadingLensMeta(lens).id;
}

/** Coerce an arbitrary numeric/string token into a valid `ReadingLensLevel`, or `null` if unrecognized. */
export function parseReadingLensToken(raw: string | number | null | undefined): ReadingLensLevel | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === "number") {
    return Number.isInteger(raw) && raw >= 0 && raw <= 4 ? (raw as ReadingLensLevel) : null;
  }
  const s = raw.trim().toLowerCase();
  if (!s) return null;
  if (s === "0" || s === "1" || s === "2" || s === "3" || s === "4") {
    return Number(s) as ReadingLensLevel;
  }
  if (Object.hasOwn(LENS_ID_TO_LEVEL, s)) {
    return LENS_ID_TO_LEVEL[s as ReadingLensId];
  }
  return null;
}

/**
 * Compute concrete UI/apparatus visibility flags for a given `ReadingLensLevel`
 * and optional user display preferences.
 *
 * Inline `step_he` subheadings are ON by default whenever `lens >= 1` (and always
 * hidden in `0: daf_naki`), unless explicitly disabled via `showInlineSubheadings: false`.
 */
export function resolveReadingLensCapabilities(
  lens: ReadingLensLevel,
  overrides?: ReadingLensOverrides,
): ReadingLensCapabilities {
  const hasBiur = lens >= 1;
  const hasTziyun = lens >= 2;
  const hasBeitMidrash = lens >= 3;
  const hasCritical = lens >= 4;

  return {
    lens,
    lensId: readingLensIdFromLevel(lens),
    kinyan: overrides?.kinyan === true,
    showNikud: overrides?.showNikud ?? hasBiur,
    showPunct: overrides?.showPunct ?? hasBiur,
    showRasheiTevos: hasBiur,
    showGlosses: hasBiur,
    showInlineSubheadings: hasBiur && overrides?.showInlineSubheadings !== false,
    showDiscoursePivots: overrides?.showDiscoursePivots === true,
    showCitations: hasTziyun,
    showParallels: hasBeitMidrash,
    showSelfRefs: hasBeitMidrash,
    showBacklinks: hasBeitMidrash,
    showExpoundersAndWitnesses: hasBeitMidrash,
    showTypos: hasCritical,
    showDiyukCheck: hasCritical,
    showWordDiff: hasCritical,
    showAuditSeal: hasCritical,
  };
}

export interface ParsedReadingLensRoute {
  readonly lens: ReadingLensLevel;
  readonly lensId: ReadingLensId;
  readonly kinyan: boolean;
  readonly legacyMode: StudyMode;
}

function readQueryField(
  source: URLSearchParams | string | Readonly<Record<string, string | null | undefined>>,
  key: string,
): string | null {
  if (typeof source === "string") {
    const clean = source.startsWith("?") ? source.slice(1) : source;
    return new URLSearchParams(clean).get(key);
  }
  if (source instanceof URLSearchParams) {
    return source.get(key);
  }
  return source[key] ?? null;
}

/**
 * Parse `?lens=0..4` and legacy `?mode=pure|elucidated|kinyan` (+ optional `?kinyan=1`)
 * into a unified `{ lens, lensId, kinyan, legacyMode }` state:
 *   - `mode=pure` -> `lens: 0` (unless explicit `lens` overrides it)
 *   - `mode=elucidated` (default) -> `lens: 3`
 *   - `mode=kinyan` -> `kinyan: true` (orthogonal veil; defaults to `lens: 3` unless `?lens=` is set)
 */
export function parseReadingLensFromParams(
  source: URLSearchParams | string | Readonly<Record<string, string | null | undefined>>,
): ParsedReadingLensRoute {
  const rawLens = readQueryField(source, "lens");
  const rawMode = (readQueryField(source, "mode") || "").trim().toLowerCase();
  const rawKinyan = (readQueryField(source, "kinyan") || "").trim().toLowerCase();

  const explicitLens = parseReadingLensToken(rawLens);
  const kinyan =
    rawMode === "kinyan" || rawKinyan === "1" || rawKinyan === "true";

  let lens: ReadingLensLevel;
  if (explicitLens !== null) {
    lens = explicitLens;
  } else if (rawMode === "pure") {
    lens = 0;
  } else {
    lens = DEFAULT_READING_LENS;
  }

  const legacyMode: StudyMode = kinyan
    ? "kinyan"
    : lens === 0
      ? "pure"
      : "elucidated";

  return {
    lens,
    lensId: readingLensIdFromLevel(lens),
    kinyan,
    legacyMode,
  };
}

/** Map a legacy `StudyMode` directly to its initial `ReadingLensLevel` and `kinyan` flag. */
export function mapLegacyStudyModeToLens(mode: string | null | undefined): ParsedReadingLensRoute {
  return parseReadingLensFromParams({ mode: mode ?? null });
}

/**
 * Serialize `{ lens, kinyan }` back into minimal URL query parameters while
 * maintaining backward compatibility with existing `?mode=` links.
 */
export function serializeReadingLensToParams(state: {
  readonly lens: ReadingLensLevel;
  readonly kinyan?: boolean | undefined;
}): {
  readonly lensParam: string | null;
  readonly modeParam: StudyMode;
} {
  const kinyan = state.kinyan === true;
  const modeParam: StudyMode = kinyan
    ? "kinyan"
    : state.lens === 0
      ? "pure"
      : "elucidated";

  // Omit `?lens=` when already uniquely represented by default (`3`) or `mode=pure` (`0` without kinyan)
  const needsExplicitLens =
    kinyan ? state.lens !== DEFAULT_READING_LENS : state.lens !== 0 && state.lens !== DEFAULT_READING_LENS;

  return {
    lensParam: needsExplicitLens ? String(state.lens) : null,
    modeParam,
  };
}

/* --------------------------------------------------------------------------
   2. 2-Tier Apparatus Partitioning (Biur vs. Tziyun) & Inline Subheadings
   -------------------------------------------------------------------------- */

export interface InlineSubheadingItem {
  readonly segIndex: number;
  readonly subIndex: number | null;
  readonly rawStart: number;
  readonly rawEnd: number;
  readonly stepHe: string;
}

export interface SegmentBiurTier {
  readonly segIndex: number;
  readonly subheadings: readonly InlineSubheadingItem[];
  readonly glosses: readonly TermGloss[];
  readonly rasheiTevos: readonly RasheiTevosSpan[];
  readonly typos: readonly TypoCorrectionSpan[];
}

export interface SegmentTziyunTier {
  readonly segIndex: number;
  readonly citations: readonly Citation[];
  readonly parallels: readonly Parallel[];
  readonly selfRefs: readonly SelfRef[];
}

export interface PartitionedSegmentApparatus {
  readonly segIndex: number;
  readonly biur: SegmentBiurTier;
  readonly tziyun: SegmentTziyunTier;
}

/**
 * Extract inline `step_he` subheadings for a segment: prefers `editorial.sub_segments`
 * when present, falling back to the segment-level `step_he`. Returns `[]` when
 * `capabilities.showInlineSubheadings` is false or on `year_header` segments.
 */
export function getSegmentInlineSubheadings(
  segment: Segment,
  capabilities: Pick<ReadingLensCapabilities, "showInlineSubheadings">,
): readonly InlineSubheadingItem[] {
  if (!capabilities.showInlineSubheadings || segment.discourse_role === "year_header") {
    return [];
  }
  const subs: readonly SubSegment[] = segment.editorial?.sub_segments ?? [];
  if (subs.length > 0) {
    const items: InlineSubheadingItem[] = [];
    for (const sub of subs) {
      const label = (sub.step_he || "").trim();
      if (label) {
        items.push({
          segIndex: segment.seg_index,
          subIndex: sub.sub_index,
          rawStart: sub.raw_start,
          rawEnd: sub.raw_end,
          stepHe: label,
        });
      }
    }
    if (items.length > 0) return items;
  }

  const segStep = (segment.step_he || "").trim();
  if (!segStep) return [];
  return [
    {
      segIndex: segment.seg_index,
      subIndex: null,
      rawStart: 0,
      rawEnd: segment.source_raw.length,
      stepHe: segStep,
    },
  ];
}

/**
 * Partition a maamar's apparatus per segment into *Ohev Yisrael*-style dual tiers:
 *   - Tier 1 (`biur`): inline `step_he` subheadings, `glosses_he`, `rashei_tevos`, `typos`
 *   - Tier 2 (`tziyun`): `citations`, `parallels`, `self_refs`
 * filtered according to the active `ReadingLensCapabilities`.
 */
export function partitionMaamarApparatus(
  maamar: Maamar,
  capabilities: ReadingLensCapabilities,
): readonly PartitionedSegmentApparatus[] {
  const citsBySeg = new Map<number, Citation[]>();
  if (capabilities.showCitations) {
    for (const c of maamar.citations ?? []) {
      let arr = citsBySeg.get(c.seg_index);
      if (arr === undefined) {
        arr = [];
        citsBySeg.set(c.seg_index, arr);
      }
      arr.push(c);
    }
  }

  const parsBySeg = new Map<number, Parallel[]>();
  if (capabilities.showParallels) {
    for (const p of maamar.parallels ?? []) {
      let arr = parsBySeg.get(p.seg_index);
      if (arr === undefined) {
        arr = [];
        parsBySeg.set(p.seg_index, arr);
      }
      arr.push(p);
    }
  }

  const srefsBySeg = new Map<number, SelfRef[]>();
  if (capabilities.showSelfRefs) {
    for (const sr of maamar.self_refs ?? []) {
      let arr = srefsBySeg.get(sr.seg_index);
      if (arr === undefined) {
        arr = [];
        srefsBySeg.set(sr.seg_index, arr);
      }
      arr.push(sr);
    }
  }

  return maamar.segments.map((seg) => ({
    segIndex: seg.seg_index,
    biur: {
      segIndex: seg.seg_index,
      subheadings: getSegmentInlineSubheadings(seg, capabilities),
      glosses: capabilities.showGlosses ? (seg.glosses_he ?? []) : [],
      rasheiTevos: capabilities.showRasheiTevos ? (seg.rashei_tevos ?? []) : [],
      typos: capabilities.showTypos ? (seg.typos ?? []) : [],
    },
    tziyun: {
      segIndex: seg.seg_index,
      citations: citsBySeg.get(seg.seg_index) ?? [],
      parallels: parsBySeg.get(seg.seg_index) ?? [],
      selfRefs: srefsBySeg.get(seg.seg_index) ?? [],
    },
  }));
}

/* --------------------------------------------------------------------------
   3. Consonant-Locked Reversible Rabbinic Discourse-Pivot Detector
   -------------------------------------------------------------------------- */

export type DiscoursePivotKind =
  | "opening"
  | "question"
  | "contrast"
  | "resolution"
  | "elaboration";

export interface DiscoursePivotCueSpec {
  readonly canonicalCue: string;
  readonly variants: readonly string[];
  readonly kind: DiscoursePivotKind;
}

export const DISCOURSE_PIVOT_CUES: readonly DiscoursePivotCueSpec[] = [
  { canonicalCue: "אך יש להבין", variants: ["אך יש להבין", 'אך י"ל'], kind: "question" },
  { canonicalCue: "ולפי זה יובן", variants: ["ולפי זה יובן", 'ולפ"ז יובן'], kind: "resolution" },
  { canonicalCue: "אבל באמת", variants: ["אבל באמת"], kind: "contrast" },
  { canonicalCue: "הנה כתיב", variants: ["הנה כתיב"], kind: "opening" },
  { canonicalCue: "ובזה יובן", variants: ["ובזה יובן"], kind: "resolution" },
  { canonicalCue: "והענין הוא", variants: ["והענין הוא", "והעניין הוא"], kind: "elaboration" },
  { canonicalCue: "ונראה לומר", variants: ["ונראה לומר"], kind: "resolution" },
  { canonicalCue: "ויש לומר", variants: ["ויש לומר", 'וי"ל'], kind: "resolution" },
  {
    canonicalCue: 'עוד י"ל',
    variants: ['עוד י"ל', 'ועוד י"ל', 'דעוד י"ל', "עוד יש לומר", "ועוד יש לומר"],
    kind: "elaboration",
  },
  { canonicalCue: "להבין", variants: ["להבין", "ולהבין"], kind: "opening" },
  { canonicalCue: "אמנם", variants: ["אמנם", "ואמנם"], kind: "contrast" },
  { canonicalCue: "והנה", variants: ["והנה"], kind: "opening" },
];

export interface DiscoursePivotSpan {
  /** Inclusive UTF-16 start offset into the exact input string `text`. */
  readonly start: number;
  /** Exclusive UTF-16 end offset into `text` (includes trailing combining marks on the final letter). */
  readonly end: number;
  /** Exact substring `text.slice(start, end)` — zero consonant or diacritic mutation. */
  readonly matchedText: string;
  readonly canonicalCue: string;
  readonly kind: DiscoursePivotKind;
}

interface CompiledPivotPattern {
  readonly canonicalCue: string;
  readonly normVariant: string;
  readonly kind: DiscoursePivotKind;
}

const COMPILED_PIVOT_PATTERNS: readonly CompiledPivotPattern[] = (() => {
  const flat: CompiledPivotPattern[] = [];
  for (const spec of DISCOURSE_PIVOT_CUES) {
    for (const v of spec.variants) {
      const normVariant = normalizeHebrewQuotes(stripHebrewDiacritics(v))
        .replace(/\u05BE/g, " ")
        .replace(/\s+/g, " ")
        .trim();
      if (normVariant) {
        flat.push({
          canonicalCue: spec.canonicalCue,
          normVariant,
          kind: spec.kind,
        });
      }
    }
  }
  // Longest-first so "אך יש להבין" wins over "להבין" and "הנה כתיב" wins over bare cues
  flat.sort((a, b) => b.normVariant.length - a.normVariant.length);
  return flat;
})();

function isCombiningHebrewMark(ch: string): boolean {
  const code = ch.charCodeAt(0);
  return (
    code >= 0x0591 &&
    code <= 0x05c7 &&
    code !== 0x05be &&
    code !== 0x05c0 &&
    code !== 0x05c3 &&
    code !== 0x05c6
  );
}

function isHebrewWordChar(ch: string): boolean {
  const code = ch.charCodeAt(0);
  return (code >= 0x05d0 && code <= 0x05ea) || ch === '"' || ch === "'";
}

/**
 * Detect Rabbinic discourse-pivot phrases (`להבין`, `הנה כתיב`, `והנה`, `אמנם`,
 * `אך יש להבין`, `אבל באמת`, `ויש לומר`, `ונראה לומר`, `ובזה יובן`, `ולפי זה יובן`,
 * `והענין הוא`, `עוד י"ל`) in either `source_raw` or `source_nikud`.
 *
 * Returns non-overlapping, ascending `[start, end)` character spans directly into `text`
 * without altering a single consonant, vowel mark, or punctuation character.
 */
export function detectDiscoursePivots(text: string): readonly DiscoursePivotSpan[] {
  if (!text) return [];

  // Build normalized consonant+space string with exact index map back into `text`
  let norm = "";
  const normToOrigStart: number[] = [];
  const normToOrigEnd: number[] = [];
  let prevWasSpace = false;

  let i = 0;
  while (i < text.length) {
    const ch = text[i] ?? "";
    if (isCombiningHebrewMark(ch)) {
      // Extend the end offset of the preceding base character so slicing never splits a letter from its nikud
      if (normToOrigEnd.length > 0) {
        normToOrigEnd[normToOrigEnd.length - 1] = i + 1;
      }
      i++;
      continue;
    }

    if (ch === "\u05BE" || /\s/.test(ch)) {
      if (!prevWasSpace && norm.length > 0) {
        norm += " ";
        normToOrigStart.push(i);
        normToOrigEnd.push(i + 1);
        prevWasSpace = true;
      } else if (prevWasSpace && normToOrigEnd.length > 0) {
        normToOrigEnd[normToOrigEnd.length - 1] = i + 1;
      }
      i++;
      continue;
    }

    // Handle doubled ASCII apostrophe '' -> "
    if (ch === "'" && text[i + 1] === "'") {
      let endIdx = i + 2;
      while (endIdx < text.length && isCombiningHebrewMark(text[endIdx] ?? "")) {
        endIdx++;
      }
      norm += '"';
      normToOrigStart.push(i);
      normToOrigEnd.push(endIdx);
      prevWasSpace = false;
      i = endIdx;
      continue;
    }

    const mapped = normalizeHebrewQuotes(ch);
    let endIdx = i + 1;
    while (endIdx < text.length && isCombiningHebrewMark(text[endIdx] ?? "")) {
      endIdx++;
    }
    norm += mapped;
    normToOrigStart.push(i);
    normToOrigEnd.push(endIdx);
    prevWasSpace = false;
    i = endIdx;
  }

  if (!norm) return [];

  const spans: DiscoursePivotSpan[] = [];
  let pos = 0;
  while (pos < norm.length) {
    const prevChar = pos > 0 ? (norm[pos - 1] ?? "") : "";
    if (prevChar !== "" && isHebrewWordChar(prevChar)) {
      pos++;
      continue;
    }

    let matched: CompiledPivotPattern | null = null;
    for (const pat of COMPILED_PIVOT_PATTERNS) {
      if (!norm.startsWith(pat.normVariant, pos)) continue;
      const afterPos = pos + pat.normVariant.length;
      const nextChar = afterPos < norm.length ? (norm[afterPos] ?? "") : "";
      if (nextChar !== "" && isHebrewWordChar(nextChar)) continue;
      matched = pat;
      break;
    }

    if (matched !== null) {
      const origStart = normToOrigStart[pos];
      const origEnd = normToOrigEnd[pos + matched.normVariant.length - 1];
      if (origStart !== undefined && origEnd !== undefined && origEnd > origStart) {
        spans.push({
          start: origStart,
          end: origEnd,
          matchedText: text.slice(origStart, origEnd),
          canonicalCue: matched.canonicalCue,
          kind: matched.kind,
        });
      }
      pos += matched.normVariant.length;
    } else {
      pos++;
    }
  }

  return spans;
}

/* --------------------------------------------------------------------------
   4. Objective Lashon Difficulty & Reading-Time Profiler
   -------------------------------------------------------------------------- */

export type ReadingTimeBucket = "5m" | "15m" | "30m+";
export type LashonDifficultyTier = "accessible" | "moderate" | "intensive";

export interface SegmentDifficultyProfile {
  readonly segIndex: number;
  readonly wordCount: number;
  /** Rashei Tevos occurrences per 100 words. */
  readonly rtPer100Words: number;
  /** Normalized Rashei Tevos density (`0..1`). */
  readonly rtDensity: number;
  /** Normalized Aramaic lexical/morphological density (`0..1`). */
  readonly aramaicDensity: number;
  /** Normalized Kabbalistic/Zohar terminology & citation density (`0..1`). */
  readonly kabbalahDensity: number;
  /** Normalized composite difficulty heat (`0..1`) for `MiniOutline` heat-bars. */
  readonly heat: number;
}

export interface MaamarDifficultyProfile {
  readonly maamarId: string;
  readonly wordCount: number;
  readonly estMinutes: number;
  readonly timeBucket: ReadingTimeBucket;
  readonly rtPer100Words: number;
  readonly rtDensity: number;
  readonly aramaicDensity: number;
  readonly kabbalahDensity: number;
  readonly overallHeat: number;
  readonly difficultyTier: LashonDifficultyTier;
  readonly segmentHeats: readonly SegmentDifficultyProfile[];
}

const ARAMAIC_LEXICAL_MARKERS: ReadonlySet<string> = new Set([
  "דאיתא",
  "איתא",
  "כדאיתא",
  "אמרינן",
  "קאמר",
  "דקאמר",
  "שפיר",
  "ליכא",
  "איכא",
  "מאי",
  "האי",
  "הכי",
  "בגין",
  "דאורייתא",
  "דרבנן",
  "לית",
  "נפקא",
  "מינה",
  "גופא",
  "תניא",
  "איתמר",
  "השתא",
  "אלמא",
  "מנא",
  "דלא",
  "כלא",
  "כולא",
  "חד",
  "תרי",
  "תלתא",
  "קמא",
  "בתרא",
  "עלמא",
  "מלכא",
  "קודשא",
  "בריך",
]);

const KABBALAH_LEXICAL_MARKERS: ReadonlySet<string> = new Set([
  "צמצום",
  "ספירות",
  "ספירה",
  "אצילות",
  "פרצוף",
  "פרצופים",
  "קליפה",
  "קליפות",
  "ניצוצות",
  "ניצוץ",
  "היולי",
  "זעיר",
  "אנפין",
  "נוקבא",
  "מלכות",
  "תפארת",
  "יסוד",
  "כתר",
  "בינה",
  "חכמה",
  "גבורה",
  "חסד",
  "נצח",
  "הוד",
  "מוחין",
  "מוחא",
  "אורות",
  "כלים",
  "שבירת",
  "תיקון",
  "שכינה",
  "שכינתא",
  "זוהר",
]);

function clamp01(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 0;
  if (value >= 1) return 1;
  return Number(value.toFixed(4));
}

export function classifyReadingTimeBucket(estMinutes: number): ReadingTimeBucket {
  if (estMinutes <= 7) return "5m";
  if (estMinutes <= 20) return "15m";
  return "30m+";
}

/** Fast deterministic time-bucket helper for ToC rows before full maamar shards are fetched. */
export function profileTocStatsTimeBucket(stats: TocMaamarStats): {
  readonly estMinutes: number;
  readonly timeBucket: ReadingTimeBucket;
} {
  const est =
    stats.estimated_minutes >= 1
      ? Math.round(stats.estimated_minutes)
      : Math.max(1, Math.round(stats.word_count / 115));
  return {
    estMinutes: est,
    timeBucket: classifyReadingTimeBucket(est),
  };
}

/** Compute objective *Lashon* difficulty metrics and a `[0, 1]` heat score for one segment. */
export function profileSegmentDifficulty(
  segment: Segment,
  segmentCitations: readonly Citation[] = [],
  segmentParallels: readonly Parallel[] = [],
): SegmentDifficultyProfile {
  if (segment.discourse_role === "year_header") {
    return {
      segIndex: segment.seg_index,
      wordCount: 0,
      rtPer100Words: 0,
      rtDensity: 0,
      aramaicDensity: 0,
      kabbalahDensity: 0,
      heat: 0,
    };
  }

  HEBREW_DIACRITICS_NO_MAQAF_RE.lastIndex = 0;
  const unpointed = normalizeHebrewQuotes(stripHebrewDiacritics(segment.source_raw)).replace(
    /\u05BE/g,
    " ",
  );
  const rawTokens = unpointed
    .split(/\s+/)
    .map((t) => t.replace(/^[^א-ת]+|[^א-ת"']+$/g, ""))
    .filter((t) => countHebrewLetters(t) >= 1);

  const wordCount = rawTokens.length;
  if (wordCount === 0) {
    return {
      segIndex: segment.seg_index,
      wordCount: 0,
      rtPer100Words: 0,
      rtDensity: 0,
      aramaicDensity: 0,
      kabbalahDensity: 0,
      heat: 0,
    };
  }

  let explicitRtCount = segment.rashei_tevos?.length ?? 0;
  let inlineAcronymCount = 0;
  let aramaicHits = 0;
  let kabbalahHits = 0;

  for (const tok of rawTokens) {
    if (tok.includes('"') || tok.endsWith("'")) {
      inlineAcronymCount++;
    }
    const pureLetters = tok.replace(/[^א-ת]/g, "");
    if (!pureLetters) continue;

    // Strip 1 leading proclitic for lexical marker detection
    const stripped1 =
      pureLetters.length >= 4 && "הובלמשכד".includes(pureLetters[0] ?? "")
        ? pureLetters.slice(1)
        : pureLetters;

    if (
      ARAMAIC_LEXICAL_MARKERS.has(pureLetters) ||
      ARAMAIC_LEXICAL_MARKERS.has(stripped1) ||
      (pureLetters.length >= 5 &&
        (pureLetters.endsWith("תא") || pureLetters.endsWith("נא") || pureLetters.endsWith("יהון")))
    ) {
      aramaicHits++;
    }

    if (KABBALAH_LEXICAL_MARKERS.has(pureLetters) || KABBALAH_LEXICAL_MARKERS.has(stripped1)) {
      kabbalahHits++;
    }
  }

  if (explicitRtCount === 0) {
    explicitRtCount = inlineAcronymCount;
  }

  const zoharCitCount = segmentCitations.filter((c) => c.category === "zohar_kabbalah").length;
  const rtPer100 = Number(((explicitRtCount / wordCount) * 100).toFixed(2));
  // ~14 RT per 100 words saturates RT density at 1.0
  const rtDensity = clamp01(rtPer100 / 14);
  // ~16% Aramaic markers saturates Aramaic density at 1.0
  const aramaicDensity = clamp01((aramaicHits / wordCount) / 0.16);
  // Kabbalistic terms + Zohar citations
  const kabbalahDensity = clamp01((kabbalahHits + zoharCitCount * 2.5) / Math.max(8, wordCount * 0.1));
  const apparatusDensity = clamp01(
    (segmentCitations.length + segmentParallels.length * 1.2 + (segment.glosses_he?.length ?? 0)) /
      Math.max(6, wordCount / 22),
  );
  const lengthFactor = clamp01(wordCount / 260);

  const heat = clamp01(
    0.28 * rtDensity +
      0.27 * aramaicDensity +
      0.22 * kabbalahDensity +
      0.13 * apparatusDensity +
      0.1 * lengthFactor,
  );

  return {
    segIndex: segment.seg_index,
    wordCount,
    rtPer100Words: rtPer100,
    rtDensity,
    aramaicDensity,
    kabbalahDensity,
    heat,
  };
}

/**
 * Profile an entire `Maamar` shard for objective *Lashon* difficulty,
 * complexity-adjusted study time (`estMinutes`, `timeBucket: "5m" | "15m" | "30m+"`),
 * RT/Aramaic/Kabbalah densities, and per-segment `[0, 1]` heat values.
 */
export function profileMaamarDifficulty(maamar: Maamar): MaamarDifficultyProfile {
  const citsBySeg = new Map<number, Citation[]>();
  for (const c of maamar.citations ?? []) {
    let list = citsBySeg.get(c.seg_index);
    if (list === undefined) {
      list = [];
      citsBySeg.set(c.seg_index, list);
    }
    list.push(c);
  }

  const parsBySeg = new Map<number, Parallel[]>();
  for (const p of maamar.parallels ?? []) {
    let list = parsBySeg.get(p.seg_index);
    if (list === undefined) {
      list = [];
      parsBySeg.set(p.seg_index, list);
    }
    list.push(p);
  }

  const segmentHeats = maamar.segments.map((seg) =>
    profileSegmentDifficulty(
      seg,
      citsBySeg.get(seg.seg_index) ?? [],
      parsBySeg.get(seg.seg_index) ?? [],
    ),
  );

  let totalWords = 0;
  let weightedRt = 0;
  let weightedAramaic = 0;
  let weightedKabbalah = 0;
  let weightedHeat = 0;
  let totalRtPer100Acc = 0;

  for (const sh of segmentHeats) {
    if (sh.wordCount <= 0) continue;
    totalWords += sh.wordCount;
    weightedRt += sh.rtDensity * sh.wordCount;
    weightedAramaic += sh.aramaicDensity * sh.wordCount;
    weightedKabbalah += sh.kabbalahDensity * sh.wordCount;
    weightedHeat += sh.heat * sh.wordCount;
    totalRtPer100Acc += (sh.rtPer100Words * sh.wordCount) / 100;
  }

  const rtDensity = totalWords > 0 ? clamp01(weightedRt / totalWords) : 0;
  const aramaicDensity = totalWords > 0 ? clamp01(weightedAramaic / totalWords) : 0;
  const kabbalahDensity = totalWords > 0 ? clamp01(weightedKabbalah / totalWords) : 0;
  const overallHeat = totalWords > 0 ? clamp01(weightedHeat / totalWords) : 0;
  const rtPer100Words = totalWords > 0 ? Number(((totalRtPer100Acc / totalWords) * 100).toFixed(2)) : 0;

  // Base Rabbinic reading pace (~120 wpm) slowed up to 1.55x by Lashon heat + citation lookups
  const complexityMultiplier = 1 + 0.55 * overallHeat;
  const apparatusMinutes = ((maamar.citations?.length ?? 0) * 0.12) + ((maamar.parallels?.length ?? 0) * 0.25);
  const rawMinutes = totalWords === 0 ? 1 : (totalWords / 120) * complexityMultiplier + apparatusMinutes;
  const estMinutes = Math.max(1, Math.round(rawMinutes));

  const difficultyTier: LashonDifficultyTier =
    overallHeat < 0.32 ? "accessible" : overallHeat < 0.62 ? "moderate" : "intensive";

  return {
    maamarId: maamar.maamar_id,
    wordCount: totalWords,
    estMinutes,
    timeBucket: classifyReadingTimeBucket(estMinutes),
    rtPer100Words,
    rtDensity,
    aramaicDensity,
    kabbalahDensity,
    overallHeat,
    difficultyTier,
    segmentHeats,
  };
}

/* --------------------------------------------------------------------------
   5. Deterministic Note-to-Note Pointer Deduplicator ("וראה לעיל הערה ...")
   -------------------------------------------------------------------------- */

export type NotePointerMatchReason = "sefaria_ref" | "motif_id" | "angle_id";

export interface NoteToNotePointer {
  readonly citationId: string;
  readonly currentFootnoteNum: number;
  readonly targetCitationId: string;
  readonly targetFootnoteNum: number;
  readonly targetGematriaHe: string;
  readonly matchReason: NotePointerMatchReason;
  readonly sharedKey: string;
  /** Ready-to-render Hebrew pointer string, e.g. `"וראה לעיל הערה ג׳"`. */
  readonly pointerTextHe: string;
  /** Ready-to-render English pointer string, e.g. `"See above, note 3"`. */
  readonly pointerTextEn: string;
}

function normalizeSharedRefKey(sefariaRef: string | undefined): string {
  const s = (sefariaRef || "").trim();
  if (!s || s.toLowerCase() === "unavailable") return "";
  return s.replace(/\s+/g, " ");
}

/**
 * Deterministically link repeated citations within a maamar to the earliest
 * footnote sharing the same `sefaria_ref`, `motif_id`, or `angle_id`
 * (*Sfas Emes* Or Etzion-style `"וראה לעיל הערה ..."`).
 *
 * Precedence: exact `sefaria_ref` > `motif_id` > `angle_id`.
 */
export function buildNoteToNotePointers(
  citations: readonly Citation[],
): ReadonlyMap<string, NoteToNotePointer> {
  const firstByRef = new Map<string, { readonly citationId: string; readonly num: number }>();
  const firstByMotif = new Map<string, { readonly citationId: string; readonly num: number }>();
  const firstByAngle = new Map<string, { readonly citationId: string; readonly num: number }>();
  const result = new Map<string, NoteToNotePointer>();

  for (let idx = 0; idx < citations.length; idx++) {
    const cit = citations[idx];
    if (cit === undefined) continue;
    const num = cit._num !== undefined && cit._num >= 1 ? cit._num : idx + 1;

    const refKey = normalizeSharedRefKey(cit.sefaria_ref);
    const motifKey = (cit.motif_id || "").trim();
    const angleKey = (cit.angle_id || "").trim();

    let match: {
      readonly targetCitationId: string;
      readonly targetFootnoteNum: number;
      readonly reason: NotePointerMatchReason;
      readonly key: string;
    } | null = null;

    if (refKey) {
      const prev = firstByRef.get(refKey);
      if (prev !== undefined && prev.citationId !== cit.citation_id && prev.num < num) {
        match = {
          targetCitationId: prev.citationId,
          targetFootnoteNum: prev.num,
          reason: "sefaria_ref",
          key: refKey,
        };
      }
    }

    if (match === null && motifKey) {
      const prev = firstByMotif.get(motifKey);
      if (prev !== undefined && prev.citationId !== cit.citation_id && prev.num < num) {
        match = {
          targetCitationId: prev.citationId,
          targetFootnoteNum: prev.num,
          reason: "motif_id",
          key: motifKey,
        };
      }
    }

    if (match === null && angleKey) {
      const prev = firstByAngle.get(angleKey);
      if (prev !== undefined && prev.citationId !== cit.citation_id && prev.num < num) {
        match = {
          targetCitationId: prev.citationId,
          targetFootnoteNum: prev.num,
          reason: "angle_id",
          key: angleKey,
        };
      }
    }

    if (match !== null) {
      const gem = intToGematria(match.targetFootnoteNum) || String(match.targetFootnoteNum);
      result.set(cit.citation_id, {
        citationId: cit.citation_id,
        currentFootnoteNum: num,
        targetCitationId: match.targetCitationId,
        targetFootnoteNum: match.targetFootnoteNum,
        targetGematriaHe: gem,
        matchReason: match.reason,
        sharedKey: match.key,
        pointerTextHe: `וראה לעיל הערה ${gem}`,
        pointerTextEn: `See above, note ${String(match.targetFootnoteNum)}`,
      });
    }

    if (refKey && !firstByRef.has(refKey)) {
      firstByRef.set(refKey, { citationId: cit.citation_id, num });
    }
    if (motifKey && !firstByMotif.has(motifKey)) {
      firstByMotif.set(motifKey, { citationId: cit.citation_id, num });
    }
    if (angleKey && !firstByAngle.has(angleKey)) {
      firstByAngle.set(angleKey, { citationId: cit.citation_id, num });
    }
  }

  return result;
}
