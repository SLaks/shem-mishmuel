/**
 * Token-LCS `Diyuk` Quote-vs-Source Word Diff & Rabbinic Hebrew Normalization.
 *
 * Ports `smlib.hebrew_text` and `smlib.hebrew_norm` invariants to pure,
 * zero-dependency TypeScript:
 *   - Strips nikud/cantillation (`U+0591..U+05C7`) while preserving maqaf (`U+05BE`),
 *     paseq (`U+05C0`), sof pasuq (`U+05C3`), and nun hafukha (`U+05C6`).
 *   - Unifies Divine-Name tokens (`ה'`, `אלקים`, `יי`) and Piotrkow geresh contractions.
 *   - Matches tokens across exact consonantal, ktiv malei/chaser vav/yod skeleton,
 *     and 1-3 letter Hebrew/Aramaic proclitic prefixes (with absorbed definite `ה`).
 *   - Computes weighted Token-LCS alignment with bidirectional partner indices for
 *     Alpheios-style hover tethering in `CitationSlip`.
 */

import type { Citation } from "../types/corpus.ts";

/**
 * Points + cantillation marks on Hebrew letters, explicitly excluding Masoretic
 * punctuation separators (`U+05BE` maqaf, `U+05C0` paseq, `U+05C3` sof pasuq,
 * `U+05C6` nun hafukha).
 */
export const HEBREW_DIACRITICS_NO_MAQAF_RE = /[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]/g;

const HEBREW_PRESENTATION_FORMS_RE = /[\uFB1D-\uFB4F]/;
const MASORETIC_WORD_SEPARATORS_RE = /[\u05BE\u05C0\u05C3\u05C6\u2013\u2014]/g;
const ZERO_WIDTH_BIDI_RE = /[\u200B-\u200F\u202A-\u202E\u2060\u2066-\u2069\uFEFF]/g;
const HEBREW_LETTER_GLOBAL_RE = /[\u05D0-\u05EA]/g;
const NON_HEBREW_OR_ASCII_WORD_RE = /[^\u05D0-\u05EAA-Za-z0-9\s]/g;
const INTERNAL_VAV_YOD_RE = /(?<=[\u05D0-\u05EA])[וי](?=[\u05D0-\u05EA])/g;

const FINAL_LETTER_MAP: Readonly<Record<string, string>> = {
  ך: "כ",
  ם: "מ",
  ן: "נ",
  ף: "פ",
  ץ: "צ",
};

const SINGLE_PROCLITICS: ReadonlySet<string> = new Set([
  "ה",
  "ו",
  "ב",
  "ל",
  "מ",
  "ש",
  "כ",
  "ד",
]);

const DOUBLE_PROCLITICS: ReadonlySet<string> = new Set([
  "וה",
  "וב",
  "ול",
  "ומ",
  "וש",
  "וכ",
  "וד",
  "שב",
  "של",
  "שמ",
  "שה",
  "שכ",
  "דב",
  "דל",
  "דמ",
  "דה",
  "דכ",
  "כב",
  "כד",
  "כה",
  "כמ",
  "כש",
  "בה",
  "בכ",
  "בש",
  "לה",
  "לכ",
  "למ",
  "מה",
  "מב",
  "מד",
  "מל",
  "מש",
]);

const TRIPLE_PROCLITICS: ReadonlySet<string> = (() => {
  const out = new Set<string>([
    "שבה",
    "שכה",
    "שלה",
    "שמה",
    "דבה",
    "דכה",
    "דלה",
    "דמה",
    "כשב",
    "כשה",
    "כשל",
    "כשמ",
    "לכש",
  ]);
  for (const dbl of DOUBLE_PROCLITICS) {
    if (!dbl.startsWith("ו")) {
      out.add(`ו${dbl}`);
    }
  }
  return out;
})();

const PIOTRKOW_TOKEN_EXPANSIONS: Readonly<Record<string, string>> = {
  "שיהי'": "שיהיה",
  "שהי'": "שהיה",
  "והי'": "והיה",
  "יהי'": "יהיה",
  "תהי'": "תהיה",
  "אהי'": "אהיה",
  "יחי'": "יחיה",
  "הי'": "היה",
  "ואפי'": "ואפילו",
  "שאפי'": "שאפילו",
  "דאפי'": "דאפילו",
  "אפי'": "אפילו",
  "שבבחי'": "שבבחינת",
  "ובבחי'": "ובבחינת",
  "בבחי'": "בבחינת",
  "לבחי'": "לבחינת",
  "מבחי'": "מבחינת",
  "מהבחי'": "מהבחינת",
  "הבחי'": "הבחינה",
  "ובחי'": "ובחינת",
  "שבחי'": "שבחינת",
  "כבחי'": "כבחינת",
  "בחי'": "בחינת",
  "דאי'": "דאיתא",
  "אי'": "איתא",
  "כתי'": "כתיב",
  "דכתי'": "דכתיב",
  "אמרי'": "אמרינן",
  "ברי'": "בריה",
  "הוי'": "יהוה",
};

const DIVINE_TOKEN_EXPANSIONS: Readonly<Record<string, string>> = {
  אלקים: "אלהים",
  אלוקים: "אלהים",
  אלוהים: "אלהים",
  באלקים: "באלהים",
  לאלקים: "לאלהים",
  מאלקים: "מאלהים",
  ואלקים: "ואלהים",
  שאלקים: "שאלהים",
  האלקים: "האלהים",
  אלקי: "אלהי",
  אלוקי: "אלהי",
  באלקי: "באלהי",
  לאלקי: "לאלהי",
  אלקינו: "אלהינו",
  אלוקינו: "אלהינו",
  אלקיך: "אלהיך",
  אלוקיך: "אלהיך",
  אלקיו: "אלהיו",
  אלוקיו: "אלהיו",
  אלקיכם: "אלהיכם",
  אלוקיכם: "אלהיכם",
  "ה'": "יהוה",
  יי: "יהוה",
  'י"י': "יהוה",
  הויה: "יהוה",
};

const ELLIPSIS_TOKENS: ReadonlySet<string> = new Set([
  "וגו'",
  "וגו",
  "וגומר",
  "וכו'",
  "וכו",
  "וכולי",
  "...",
  "…",
]);

/** Decompose Hebrew presentation forms (`U+FB1D..U+FB4F`) and strip nikud/taamim while preserving maqaf (`U+05BE`). */
export function stripHebrewDiacritics(text: string | null | undefined): string {
  if (!text) return "";
  const base = HEBREW_PRESENTATION_FORMS_RE.test(text) ? text.normalize("NFKC") : text;
  return base.replace(ZERO_WIDTH_BIDI_RE, "").replace(HEBREW_DIACRITICS_NO_MAQAF_RE, "");
}

/** Normalize Hebrew gershayim/geresh and typographic quotes to ASCII `"` and `'`. */
export function normalizeHebrewQuotes(text: string | null | undefined): string {
  if (!text) return "";
  return text
    .replace(/[\u05F4\u201C\u201D\u201E\u201F]/g, '"')
    .replace(/''/g, '"')
    .replace(/[\u05F3\u2018\u2019`]/g, "'");
}

/** Fold Hebrew final letters (`ךםןףץ`) into their medial forms (`כמנפצ`). */
export function foldFinalHebrewLetters(text: string | null | undefined): string {
  if (!text) return "";
  let out = "";
  for (const ch of text) {
    out += FINAL_LETTER_MAP[ch] ?? ch;
  }
  return out;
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

/**
 * Expand standalone & proclitic Divine-Name tokens (`ה'`, `בה'`, `וה'`, `אלקים`)
 * and Piotrkow geresh contractions on a single quote-normalized token.
 */
export function expandRabbinicToken(rawToken: string): string {
  const clean = normalizeHebrewQuotes(stripHebrewDiacritics(rawToken)).trim();
  if (!clean) return "";

  const piot = PIOTRKOW_TOKEN_EXPANSIONS[clean];
  if (piot !== undefined) return piot;

  const div = DIVINE_TOKEN_EXPANSIONS[clean];
  if (div !== undefined) return div;

  // Proclitic + ה' (e.g., בה', לה', וה', ובה', שה')
  if (clean.endsWith("ה'") && clean.length > 2) {
    const pref = clean.slice(0, -2);
    if (isValidProcliticPrefix(pref)) {
      return `${pref}יהוה`;
    }
  }

  return clean
    .replace(/אלוקים/g, "אלהים")
    .replace(/אלקים/g, "אלהים");
}

/**
 * Normalize a Hebrew/ASCII text span to maqaf-split consonantal search form
 * (porting `smlib.hebrew_norm.norm_search_text`).
 */
export function normalizeHebrewSearchConsonants(
  text: string | null | undefined,
  options?: { readonly foldFinals?: boolean | undefined },
): string {
  if (!text) return "";
  const spaced = normalizeHebrewQuotes(stripHebrewDiacritics(text)).replace(
    MASORETIC_WORD_SEPARATORS_RE,
    " ",
  );
  const rawParts = spaced.split(/\s+/);
  const normParts: string[] = [];
  for (const part of rawParts) {
    const trimmed = part.replace(/^[^א-תA-Za-z0-9]+|[^א-תA-Za-z0-9']+$/g, "");
    if (!trimmed) continue;
    const expanded = expandRabbinicToken(trimmed);
    const cleaned = expanded.replace(NON_HEBREW_OR_ASCII_WORD_RE, "").toLowerCase();
    if (cleaned) {
      normParts.push(options?.foldFinals === true ? foldFinalHebrewLetters(cleaned) : cleaned);
    }
  }
  return normParts.join(" ");
}

/**
 * Ktiv malei/chaser tolerant skeleton: strips internal `ו` and `י` on
 * consonantal tokens of length >= 3 while keeping initial/final matres lectionis.
 */
export function hebrewConsonantSkeleton(word: string): string {
  const folded = foldFinalHebrewLetters(word);
  if (folded.length < 3) return folded;
  return folded.replace(INTERNAL_VAV_YOD_RE, "");
}

/**
 * Strip up to `maxStrip` (1..3) valid proclitic letters from a normalized Hebrew token,
 * returning all valid `(prefix, stem, definiteHeRestored)` decompositions where the
 * remaining stem has at least `minCoreLen` Hebrew letters.
 */
export interface ProcliticDecomposition {
  readonly prefix: string;
  readonly stem: string;
  readonly definiteHeRestored: boolean;
}

export function decomposeHebrewProclitics(
  word: string,
  minCoreLen = 2,
): readonly ProcliticDecomposition[] {
  const out: ProcliticDecomposition[] = [];
  if (!word) return out;
  out.push({ prefix: "", stem: word, definiteHeRestored: false });

  for (let plen = 1; plen <= 3; plen++) {
    if (word.length <= plen) break;
    const pref = word.slice(0, plen);
    const rest = word.slice(plen);
    if (!isValidProcliticPrefix(pref)) continue;
    if (countHebrewLetters(rest) < minCoreLen) continue;
    out.push({ prefix: pref, stem: rest, definiteHeRestored: false });

    const lastPref = pref[pref.length - 1];
    if ((lastPref === "ב" || lastPref === "כ" || lastPref === "ל") && !rest.startsWith("ה")) {
      out.push({ prefix: pref, stem: `ה${rest}`, definiteHeRestored: true });
    }
  }
  return out;
}

/**
 * Morphological core stem stripping proclitics, hitpael/nitpael verbal prefixes,
 * and common Hebrew/Aramaic plural/possessive suffixes (porting `core_hebrew_stem`).
 */
export function coreHebrewStem(word: string, options?: { readonly foldFinals?: boolean | undefined }): string {
  let w = stripHebrewDiacritics(word).replace(/[^\u05D0-\u05EA]/g, "");
  if (options?.foldFinals === true) {
    w = foldFinalHebrewLetters(w);
  }
  if (w.length <= 3) return w;

  // Strip 1-2 letter proclitic stack first when ≥ 4 letters remain (e.g. ובהתכללותם -> התכללותם)
  if (w.length - 2 >= 3 && DOUBLE_PROCLITICS.has(w.slice(0, 2))) {
    w = w.slice(2);
  } else if (w.length - 1 >= 3 && SINGLE_PROCLITICS.has(w.slice(0, 1))) {
    w = w.slice(1);
  }

  // Strip Hitpael/Nitpael/Hifil verbal/nominalizing prefixes when ≥ 3 root letters remain
  for (const pref of ["הת", "מת", "נת", "תת", "מש", "הש"]) {
    if (w.length - pref.length >= 4 && w.startsWith(pref)) {
      w = w.slice(pref.length);
      break;
    }
  }

  const suffixes =
    options?.foldFinals === true
      ? [
          "ותיהמ",
          "ותיהנ",
          "ותיכמ",
          "ותיכנ",
          "ותיו",
          "ותמ",
          "ותנ",
          "ותי",
          "יהונ",
          "יכונ",
          "יהו",
          "יימ",
          "יהמ",
          "יהנ",
          "יכמ",
          "יכנ",
          "ות",
          "ימ",
          "ינ",
          "יה",
          "המ",
          "הנ",
          "כמ",
          "כנ",
          "נו",
          "מ",
          "נ",
          "כ",
          "ו",
          "ה",
          "י",
          "א",
        ]
      : [
          "ותיהם",
          "ותיהן",
          "ותיכם",
          "ותיכן",
          "ותיו",
          "ותם",
          "ותן",
          "ותי",
          "יהון",
          "יכון",
          "יהו",
          "יים",
          "יהם",
          "יהן",
          "יכם",
          "יכן",
          "ות",
          "ים",
          "ין",
          "יה",
          "הם",
          "הן",
          "כם",
          "כן",
          "נו",
          "ם",
          "ן",
          "ך",
          "ו",
          "ה",
          "י",
          "א",
        ];

  for (const suf of suffixes) {
    if (w.length - suf.length >= 3 && w.endsWith(suf)) {
      w = w.slice(0, -suf.length);
      break;
    }
  }
  return w;
}

export type DiyukTokenMatchTier = "exact" | "orthographic" | "proclitic";
export type DiyukQuoteTokenKind = "shared" | "author_added";
export type DiyukSourceTokenKind = "shared" | "source_omitted";
export type DiyukUnifiedTokenKind = "shared" | "author_added" | "source_omitted";

export interface DiyukAlignedToken<K extends string = DiyukUnifiedTokenKind> {
  readonly index: number;
  readonly surface: string;
  readonly leadingTrivia: string;
  readonly trailingTrivia: string;
  readonly charStart: number;
  readonly charEnd: number;
  readonly normalized: string;
  readonly skeleton: string;
  readonly isEllipsis: boolean;
  readonly kind: K;
  readonly matchTier: DiyukTokenMatchTier | null;
  readonly partnerIndex: number | null;
}

export interface DiyukUnifiedToken {
  readonly kind: DiyukUnifiedTokenKind;
  readonly surface: string;
  readonly quoteIndex: number | null;
  readonly sourceIndex: number | null;
  readonly matchTier: DiyukTokenMatchTier | null;
  readonly isEllipsis: boolean;
}

export type DiyukVariantClass =
  | "verbatim"
  | "orthographic_or_proclitic"
  | "ellipsis_abbreviation"
  | "paraphrase_or_reframe";

export interface DiyukDiffSummary {
  readonly sharedCount: number;
  readonly exactCount: number;
  readonly orthographicCount: number;
  readonly procliticCount: number;
  readonly authorAddedCount: number;
  readonly sourceOmittedCount: number;
  readonly ellipsisCount: number;
  readonly similarity: number;
  readonly variantClass: DiyukVariantClass;
}

export interface DiyukDiffOptions {
  /**
   * Optional precomputed `[start, end]` spans into `sourceText` (e.g. `citation.quote_spans`).
   * When provided and `focusOnQuoteSpans` is not false, crops `sourceText` to the span envelope
   * before running LCS so surrounding unquoted paragraphs do not dilute the diff.
   */
  readonly quoteSpans?: readonly (readonly [number, number])[] | undefined;
  readonly focusOnQuoteSpans?: boolean | undefined;
  /**
   * When true and `sourceText` has > 2.5x as many tokens as `quoteText`, trims leading/trailing
   * unmatched source context outside the tightest matched source span (+/- `contextTokens` padding).
   */
  readonly trimLongSourceContext?: boolean | undefined;
  readonly contextTokens?: number | undefined;
}

export interface DiyukDiffResult {
  readonly quoteText: string;
  readonly sourceText: string;
  readonly sourceWindowOffset: number;
  readonly quoteTokens: readonly DiyukAlignedToken<DiyukQuoteTokenKind>[];
  readonly sourceTokens: readonly DiyukAlignedToken<DiyukSourceTokenKind>[];
  readonly unifiedTokens: readonly DiyukUnifiedToken[];
  readonly summary: DiyukDiffSummary;
}

interface RawWordToken {
  readonly index: number;
  readonly surface: string;
  readonly leadingTrivia: string;
  readonly trailingTrivia: string;
  readonly charStart: number;
  readonly charEnd: number;
  readonly normalized: string;
  readonly skeleton: string;
  readonly isEllipsis: boolean;
  readonly decomps: readonly ProcliticDecomposition[];
  readonly skelDecomps: readonly ProcliticDecomposition[];
}

const TOKEN_SEPARATOR_RE = /[\s\u05BE\u05C0\u05C3\u05C6\u2013\u2014]+/g;
const LEADING_PUNCT_RE = /^[^\u0591-\u05C7\u05D0-\u05EAA-Za-z0-9.…]+/;
const TRAILING_PUNCT_RE = /[^\u0591-\u05C7\u05D0-\u05EAA-Za-z0-9'"׳״.…]+$/;

function isSeparatorCode(ch: string): boolean {
  return (
    ch === " " ||
    ch === "\t" ||
    ch === "\n" ||
    ch === "\r" ||
    ch === "\u00A0" ||
    ch === "\u05BE" ||
    ch === "\u05C0" ||
    ch === "\u05C3" ||
    ch === "\u05C6" ||
    ch === "\u2013" ||
    ch === "\u2014"
  );
}

function normalizeSingleTokenKey(core: string): {
  readonly normalized: string;
  readonly skeleton: string;
  readonly isEllipsis: boolean;
} {
  const quoteNorm = normalizeHebrewQuotes(stripHebrewDiacritics(core)).trim();
  const trimmedDots = quoteNorm.replace(/^[.,;:!?()[\]"]+|[.,;:!?()[\]]+$/g, "");
  if (ELLIPSIS_TOKENS.has(trimmedDots) || /^\.{2,}$/.test(trimmedDots)) {
    return { normalized: "", skeleton: "", isEllipsis: true };
  }
  const withoutTrailingPeriod = trimmedDots.replace(/\.+$/g, "");
  if (ELLIPSIS_TOKENS.has(withoutTrailingPeriod)) {
    return { normalized: "", skeleton: "", isEllipsis: true };
  }
  const expanded = expandRabbinicToken(withoutTrailingPeriod);
  const folded = foldFinalHebrewLetters(
    expanded.replace(NON_HEBREW_OR_ASCII_WORD_RE, "").toLowerCase(),
  );
  return {
    normalized: folded,
    skeleton: hebrewConsonantSkeleton(folded),
    isEllipsis: false,
  };
}

function tokenizeForDiyuk(text: string, baseOffset = 0): readonly RawWordToken[] {
  if (!text) return [];
  TOKEN_SEPARATOR_RE.lastIndex = 0;

  const chunks: { start: number; end: number }[] = [];
  let cursor = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i] ?? "";
    if (isSeparatorCode(ch)) {
      if (i > cursor) {
        chunks.push({ start: cursor, end: i });
      }
      cursor = i + 1;
    }
  }
  if (cursor < text.length) {
    chunks.push({ start: cursor, end: text.length });
  }
  if (chunks.length === 0) return [];

  const tokens: RawWordToken[] = [];
  for (let idx = 0; idx < chunks.length; idx++) {
    const chunk = chunks[idx];
    if (chunk === undefined) continue;
    const prevEnd = idx === 0 ? 0 : (chunks[idx - 1]?.end ?? 0);
    const nextStart = idx + 1 < chunks.length ? (chunks[idx + 1]?.start ?? text.length) : text.length;

    const rawChunk = text.slice(chunk.start, chunk.end);
    const leadMatch = LEADING_PUNCT_RE.exec(rawChunk);
    const leadLen = leadMatch !== null ? leadMatch[0].length : 0;
    const afterLead = rawChunk.slice(leadLen);
    const trailMatch = TRAILING_PUNCT_RE.exec(afterLead);
    const trailLen = trailMatch !== null && trailMatch[0].length < afterLead.length ? trailMatch[0].length : 0;

    const coreStart = chunk.start + leadLen;
    const coreEnd = chunk.end - trailLen;
    const surface = text.slice(coreStart, coreEnd);
    const leadingTrivia = idx === 0 ? text.slice(0, coreStart) : text.slice(prevEnd, coreStart);
    const trailingTrivia =
      idx + 1 < chunks.length
        ? text.slice(coreEnd, chunk.end)
        : text.slice(coreEnd, nextStart);

    const { normalized, skeleton, isEllipsis } = normalizeSingleTokenKey(surface);
    if (!surface || (!normalized && !isEllipsis)) {
      // Attach pure punctuation debris to previous token's trailingTrivia if possible
      const prev = tokens[tokens.length - 1];
      if (prev !== undefined) {
        tokens[tokens.length - 1] = {
          ...prev,
          trailingTrivia: prev.trailingTrivia + leadingTrivia + surface + trailingTrivia,
        };
      }
      continue;
    }

    const tokenIdx = tokens.length;
    tokens.push({
      index: tokenIdx,
      surface,
      leadingTrivia,
      trailingTrivia,
      charStart: baseOffset + coreStart,
      charEnd: baseOffset + coreEnd,
      normalized,
      skeleton,
      isEllipsis,
      decomps: isEllipsis ? [] : decomposeHebrewProclitics(normalized, 2),
      skelDecomps: isEllipsis ? [] : decomposeHebrewProclitics(skeleton, 3),
    });
  }
  return tokens;
}

interface TokenMatchScore {
  readonly tier: DiyukTokenMatchTier;
  readonly weight: number;
}

function scoreTokenPair(q: RawWordToken, s: RawWordToken): TokenMatchScore | null {
  if (q.isEllipsis || s.isEllipsis) return null;
  if (!q.normalized || !s.normalized) return null;

  if (q.normalized === s.normalized) {
    return { tier: "exact", weight: 1.0 };
  }

  if (q.skeleton.length >= 2 && q.skeleton === s.skeleton) {
    return { tier: "orthographic", weight: 0.94 };
  }

  // Aramaic/Hebrew feminine/emphatic alternation (-א <-> -ה) on >= 3-letter stems
  if (
    q.skeleton.length >= 3 &&
    s.skeleton.length === q.skeleton.length &&
    q.skeleton.slice(0, -1) === s.skeleton.slice(0, -1) &&
    ((q.skeleton.endsWith("א") && s.skeleton.endsWith("ה")) ||
      (q.skeleton.endsWith("ה") && s.skeleton.endsWith("א")))
  ) {
    return { tier: "orthographic", weight: 0.92 };
  }

  // Proclitic-aware consonantal match (min 2-letter core stem)
  for (const qd of q.decomps) {
    for (const sd of s.decomps) {
      if (qd.prefix === "" && sd.prefix === "") continue;
      if (qd.stem === sd.stem && qd.stem.length >= 2) {
        return { tier: "proclitic", weight: 0.88 };
      }
    }
  }

  // Combined proclitic + ktiv malei/chaser skeleton match (min 3-letter core skeleton)
  for (const qd of q.skelDecomps) {
    for (const sd of s.skelDecomps) {
      if (qd.prefix === "" && sd.prefix === "") continue;
      if (qd.stem === sd.stem && qd.stem.length >= 3) {
        return { tier: "proclitic", weight: 0.85 };
      }
    }
  }

  return null;
}

interface MatchedPair {
  readonly qIdx: number;
  readonly sIdx: number;
  readonly tier: DiyukTokenMatchTier;
}

function alignTokenStreams(
  qTokens: readonly RawWordToken[],
  sTokens: readonly RawWordToken[],
): readonly MatchedPair[] {
  const m = qTokens.length;
  const n = sTokens.length;
  if (m === 0 || n === 0) return [];

  const cols = n + 1;
  const dp = new Float64Array((m + 1) * cols);
  const move = new Uint8Array((m + 1) * cols); // 1 = diag match, 2 = skip q (down), 3 = skip s (right)
  const tiers: (DiyukTokenMatchTier | null)[] = new Array<DiyukTokenMatchTier | null>(m * n).fill(null);

  for (let i = m - 1; i >= 0; i--) {
    const qt = qTokens[i];
    if (qt === undefined) continue;
    for (let j = n - 1; j >= 0; j--) {
      const st = sTokens[j];
      if (st === undefined) continue;
      const cell = i * cols + j;
      const down = dp[(i + 1) * cols + j] ?? 0;
      const right = dp[i * cols + (j + 1)] ?? 0;

      let best = down >= right ? down : right;
      let bestMove = down >= right ? 2 : 3;

      const pairScore = scoreTokenPair(qt, st);
      if (pairScore !== null) {
        tiers[i * n + j] = pairScore.tier;
        const nextWasDiag =
          i + 1 < m && j + 1 < n && (move[(i + 1) * cols + (j + 1)] ?? 0) === 1;
        const contiguityBonus = nextWasDiag ? 0.002 : 0;
        const diag = pairScore.weight + contiguityBonus + (dp[(i + 1) * cols + (j + 1)] ?? 0);
        if (diag >= best - 1e-9) {
          best = diag;
          bestMove = 1;
        }
      }

      dp[cell] = best;
      move[cell] = bestMove;
    }
  }

  const pairs: MatchedPair[] = [];
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    const step = move[i * cols + j] ?? 0;
    if (step === 1) {
      const tier = tiers[i * n + j] ?? "exact";
      pairs.push({ qIdx: i, sIdx: j, tier });
      i++;
      j++;
    } else if (step === 2) {
      i++;
    } else {
      j++;
    }
  }
  return pairs;
}

function resolveSourceWindow(
  sourceText: string,
  quoteSpans?: readonly (readonly [number, number])[],
  focusOnQuoteSpans = true,
): { readonly windowText: string; readonly offset: number } {
  if (!sourceText || !focusOnQuoteSpans || quoteSpans === undefined || quoteSpans.length === 0) {
    return { windowText: sourceText, offset: 0 };
  }
  let minStart = sourceText.length;
  let maxEnd = 0;
  for (const sp of quoteSpans) {
    const s = Math.max(0, Math.min(sourceText.length, Math.trunc(sp[0])));
    const e = Math.max(s, Math.min(sourceText.length, Math.trunc(sp[1])));
    if (e > s) {
      if (s < minStart) minStart = s;
      if (e > maxEnd) maxEnd = e;
    }
  }
  if (maxEnd <= minStart) {
    return { windowText: sourceText, offset: 0 };
  }
  // Expand to full word boundaries so partial-word span boundaries never clip letters
  while (minStart > 0 && !isSeparatorCode(sourceText[minStart - 1] ?? "")) {
    minStart--;
  }
  while (maxEnd < sourceText.length && !isSeparatorCode(sourceText[maxEnd] ?? "")) {
    maxEnd++;
  }
  return {
    windowText: sourceText.slice(minStart, maxEnd),
    offset: minStart,
  };
}

/**
 * Compute Token-LCS alignment between a cited *Shem MiShmuel* quote and its
 * primary source excerpt, returning typed quote/source token streams with
 * bidirectional `partnerIndex` pointers for Alpheios-style hover tethering.
 */
export function diffQuoteAgainstSource(
  quoteText: string,
  sourceText: string,
  options?: DiyukDiffOptions,
): DiyukDiffResult {
  const { windowText: initialSource, offset: initialOffset } = resolveSourceWindow(
    sourceText,
    options?.quoteSpans,
    options?.focusOnQuoteSpans ?? true,
  );

  const qRaw = tokenizeForDiyuk(quoteText, 0);
  let sRaw = tokenizeForDiyuk(initialSource, initialOffset);
  let effectiveSourceText = initialSource;
  let effectiveSourceOffset = initialOffset;

  let pairs = alignTokenStreams(qRaw, sRaw);

  // Optional smart windowing when a long un-spanned source paragraph wraps a concise quote
  if (
    options?.trimLongSourceContext === true &&
    pairs.length > 0 &&
    qRaw.length > 0 &&
    sRaw.length > Math.max(16, Math.ceil(qRaw.length * 2.5))
  ) {
    const pad = Math.max(0, options.contextTokens ?? 3);
    const firstMatchedS = pairs[0]?.sIdx ?? 0;
    const lastMatchedS = pairs[pairs.length - 1]?.sIdx ?? sRaw.length - 1;
    const winFirstIdx = Math.max(0, firstMatchedS - pad);
    const winLastIdx = Math.min(sRaw.length - 1, lastMatchedS + pad);
    if (winFirstIdx > 0 || winLastIdx < sRaw.length - 1) {
      const firstTok = sRaw[winFirstIdx];
      const lastTok = sRaw[winLastIdx];
      if (firstTok !== undefined && lastTok !== undefined) {
        const cropStart = firstTok.charStart;
        let cropEnd = lastTok.charEnd;
        while (cropEnd < sourceText.length && !isSeparatorCode(sourceText[cropEnd] ?? "")) {
          cropEnd++;
        }
        effectiveSourceText = sourceText.slice(cropStart, cropEnd);
        effectiveSourceOffset = cropStart;
        sRaw = tokenizeForDiyuk(effectiveSourceText, effectiveSourceOffset);
        pairs = alignTokenStreams(qRaw, sRaw);
      }
    }
  }

  const qMatchMap = new Map<number, { readonly partner: number; readonly tier: DiyukTokenMatchTier }>();
  const sMatchMap = new Map<number, { readonly partner: number; readonly tier: DiyukTokenMatchTier }>();
  for (const p of pairs) {
    qMatchMap.set(p.qIdx, { partner: p.sIdx, tier: p.tier });
    sMatchMap.set(p.sIdx, { partner: p.qIdx, tier: p.tier });
  }

  let exactCount = 0;
  let orthographicCount = 0;
  let procliticCount = 0;
  let authorAddedCount = 0;
  let ellipsisCount = 0;

  const quoteTokens: DiyukAlignedToken<DiyukQuoteTokenKind>[] = qRaw.map((qt) => {
    const hit = qMatchMap.get(qt.index);
    if (hit !== undefined) {
      if (hit.tier === "exact") exactCount++;
      else if (hit.tier === "orthographic") orthographicCount++;
      else procliticCount++;
      return {
        index: qt.index,
        surface: qt.surface,
        leadingTrivia: qt.leadingTrivia,
        trailingTrivia: qt.trailingTrivia,
        charStart: qt.charStart,
        charEnd: qt.charEnd,
        normalized: qt.normalized,
        skeleton: qt.skeleton,
        isEllipsis: qt.isEllipsis,
        kind: "shared",
        matchTier: hit.tier,
        partnerIndex: hit.partner,
      };
    }
    if (qt.isEllipsis) {
      ellipsisCount++;
    } else {
      authorAddedCount++;
    }
    return {
      index: qt.index,
      surface: qt.surface,
      leadingTrivia: qt.leadingTrivia,
      trailingTrivia: qt.trailingTrivia,
      charStart: qt.charStart,
      charEnd: qt.charEnd,
      normalized: qt.normalized,
      skeleton: qt.skeleton,
      isEllipsis: qt.isEllipsis,
      kind: "author_added",
      matchTier: null,
      partnerIndex: null,
    };
  });

  let sourceOmittedCount = 0;
  const sourceTokens: DiyukAlignedToken<DiyukSourceTokenKind>[] = sRaw.map((st) => {
    const hit = sMatchMap.get(st.index);
    if (hit !== undefined) {
      return {
        index: st.index,
        surface: st.surface,
        leadingTrivia: st.leadingTrivia,
        trailingTrivia: st.trailingTrivia,
        charStart: st.charStart,
        charEnd: st.charEnd,
        normalized: st.normalized,
        skeleton: st.skeleton,
        isEllipsis: st.isEllipsis,
        kind: "shared",
        matchTier: hit.tier,
        partnerIndex: hit.partner,
      };
    }
    if (!st.isEllipsis) {
      sourceOmittedCount++;
    }
    return {
      index: st.index,
      surface: st.surface,
      leadingTrivia: st.leadingTrivia,
      trailingTrivia: st.trailingTrivia,
      charStart: st.charStart,
      charEnd: st.charEnd,
      normalized: st.normalized,
      skeleton: st.skeleton,
      isEllipsis: st.isEllipsis,
      kind: "source_omitted",
      matchTier: null,
      partnerIndex: null,
    };
  });

  // Build interleaved unified stream preserving monotonic order between matched anchors
  const unifiedTokens: DiyukUnifiedToken[] = [];
  let qi = 0;
  let si = 0;
  for (const p of pairs) {
    while (si < p.sIdx) {
      const st = sourceTokens[si];
      if (st !== undefined) {
        unifiedTokens.push({
          kind: "source_omitted",
          surface: st.surface,
          quoteIndex: null,
          sourceIndex: st.index,
          matchTier: null,
          isEllipsis: st.isEllipsis,
        });
      }
      si++;
    }
    while (qi < p.qIdx) {
      const qt = quoteTokens[qi];
      if (qt !== undefined) {
        unifiedTokens.push({
          kind: "author_added",
          surface: qt.surface,
          quoteIndex: qt.index,
          sourceIndex: null,
          matchTier: null,
          isEllipsis: qt.isEllipsis,
        });
      }
      qi++;
    }
    const qt = quoteTokens[p.qIdx];
    const st = sourceTokens[p.sIdx];
    if (qt !== undefined && st !== undefined) {
      unifiedTokens.push({
        kind: "shared",
        surface: qt.surface,
        quoteIndex: qt.index,
        sourceIndex: st.index,
        matchTier: p.tier,
        isEllipsis: false,
      });
    }
    qi = p.qIdx + 1;
    si = p.sIdx + 1;
  }
  while (si < sourceTokens.length) {
    const st = sourceTokens[si];
    if (st !== undefined) {
      unifiedTokens.push({
        kind: "source_omitted",
        surface: st.surface,
        quoteIndex: null,
        sourceIndex: st.index,
        matchTier: null,
        isEllipsis: st.isEllipsis,
      });
    }
    si++;
  }
  while (qi < quoteTokens.length) {
    const qt = quoteTokens[qi];
    if (qt !== undefined) {
      unifiedTokens.push({
        kind: "author_added",
        surface: qt.surface,
        quoteIndex: qt.index,
        sourceIndex: null,
        matchTier: null,
        isEllipsis: qt.isEllipsis,
      });
    }
    qi++;
  }

  const sharedCount = pairs.length;
  const nonEllipsisQuoteCount = Math.max(0, quoteTokens.length - ellipsisCount);
  const denom = nonEllipsisQuoteCount + sourceOmittedCount;
  const similarity = denom === 0 ? (quoteTokens.length === 0 && sourceTokens.length === 0 ? 1 : 0) : (2 * sharedCount) / (nonEllipsisQuoteCount + sourceTokens.length);

  let variantClass: DiyukVariantClass;
  if (authorAddedCount === 0 && sourceOmittedCount === 0 && ellipsisCount === 0) {
    variantClass = orthographicCount === 0 && procliticCount === 0 ? "verbatim" : "orthographic_or_proclitic";
  } else if (authorAddedCount === 0 && ellipsisCount > 0 && sharedCount >= 2) {
    variantClass = "ellipsis_abbreviation";
  } else {
    variantClass = "paraphrase_or_reframe";
  }

  return {
    quoteText,
    sourceText: effectiveSourceText,
    sourceWindowOffset: effectiveSourceOffset,
    quoteTokens,
    sourceTokens,
    unifiedTokens,
    summary: {
      sharedCount,
      exactCount,
      orthographicCount,
      procliticCount,
      authorAddedCount,
      sourceOmittedCount,
      ellipsisCount,
      similarity: Math.min(1, Math.max(0, Number(similarity.toFixed(4)))),
      variantClass,
    },
  };
}

/**
 * Convenience wrapper computing the `Diyuk` word diff directly for a `Citation`
 * (supporting primary `source_anchor` or `extra_anchors[anchorIdx - 1]` and
 * automatic `quote_spans` / long-excerpt windowing).
 */
export function diffCitationDiyuk(
  citation: Citation,
  options?: {
    readonly anchorIdx?: number | undefined;
    readonly pointedQuoteOverride?: string | undefined;
  },
): DiyukDiffResult | null {
  const anchorIdx = options?.anchorIdx ?? 0;
  const extra = anchorIdx >= 1 ? citation.extra_anchors?.[anchorIdx - 1] : undefined;
  const anchor = extra ?? citation.source_anchor;
  const quoteText = (options?.pointedQuoteOverride || anchor?.exact_text || "").trim();
  const sourceText = (extra?.excerpt_he || citation.canonical_excerpt_he || "").trim();
  if (!quoteText || !sourceText) return null;

  const quoteSpans = extra?.quote_spans ?? anchor?.quote_spans ?? citation.quote_spans;
  return diffQuoteAgainstSource(quoteText, sourceText, {
    quoteSpans,
    focusOnQuoteSpans: true,
    trimLongSourceContext: true,
    contextTokens: 3,
  });
}

/* --------------------------------------------------------------------------
   Phase 2: Typed `girsa_variant_kind` Classification & Provenance Tagging
   -------------------------------------------------------------------------- */

export type GirsaVariantKind =
  | "memory_paraphrase"
  | "alternative_girsa"
  | "intentional_reframe"
  | "exact_match";

export type GirsaVariantProvenance = "blind_verified" | "deterministic_heuristic";

export type GirsaVariantTone = "crimson" | "gold" | "muted" | "teal";

export interface GirsaVariantMeta {
  readonly kind: GirsaVariantKind;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly descriptionHe: string;
  readonly descriptionEn: string;
  readonly tone: GirsaVariantTone;
}

export const GIRSA_VARIANT_KIND_META: Readonly<Record<GirsaVariantKind, GirsaVariantMeta>> = {
  intentional_reframe: {
    kind: "intentional_reframe",
    labelHe: "שינוי מכוון לדרוש",
    labelEn: "Intentional Drush Reframe",
    descriptionHe: "המחבר שינה או ניסח מחדש את הלשון במתכוון לצורך המהלך והדרוש",
    descriptionEn: "Author deliberately reframes or adapts the wording for homiletic exposition",
    tone: "crimson",
  },
  alternative_girsa: {
    kind: "alternative_girsa",
    labelHe: "גרסה אחרת במקורות",
    labelEn: "Alternative Textual Girsa",
    descriptionHe: "חילוף גרסה מקומי המשקף נוסח אחר בדפוסים או בכתבי היד",
    descriptionEn: "Localized lexical variant reflecting an alternate textual witness or print edition",
    tone: "gold",
  },
  memory_paraphrase: {
    kind: "memory_paraphrase",
    labelHe: "ציטוט מזיכרון",
    labelEn: "Memory Paraphrase",
    descriptionHe: "ציטוט חופשי או מקוצר מזיכרון ללא כוונת דיוק מילולי",
    descriptionEn: "Free or abbreviated citation from memory without verbal diyuk",
    tone: "muted",
  },
  exact_match: {
    kind: "exact_match",
    labelHe: "לשון מדויקת",
    labelEn: "Exact Wording Match",
    descriptionHe: "הלשון המצוטטת תואמת במדויק למקור (כולל חילופי כתיב מלא וחסר)",
    descriptionEn: "Quoted wording matches the canonical source text verbatim",
    tone: "teal",
  },
};

const VALID_GIRSA_VARIANT_KINDS: ReadonlySet<string> = new Set([
  "memory_paraphrase",
  "alternative_girsa",
  "intentional_reframe",
  "exact_match",
]);

export function isGirsaVariantKind(value: unknown): value is GirsaVariantKind {
  return typeof value === "string" && VALID_GIRSA_VARIANT_KINDS.has(value);
}

export interface GirsaVariantContext {
  readonly explicitKind?: string | null | undefined;
  readonly hasVerbalDiyuk?: boolean | undefined;
  readonly diyukPhraseInSefaria?: boolean | undefined;
  readonly usageRole?: string | undefined;
  readonly girsaNoteHe?: string | undefined;
}

export interface GirsaVariantClassification {
  readonly kind: GirsaVariantKind;
  readonly provenance: GirsaVariantProvenance;
  readonly meta: GirsaVariantMeta;
  readonly provenanceLabelHe: string;
  readonly provenanceLabelEn: string;
  readonly reasonHe: string;
  readonly reasonEn: string;
}

const GIRSA_TEXTUAL_WITNESS_NOTE_RE = /(?:גרסא|גרסה|נוסח|דפוס|כת["״]י|כתב יד|שגור בפי|כך הובא)/;
const INTENTIONAL_REFRAME_NOTE_RE = /(?:שינה|שינוי מכוון|לצורך הדרוש|בדרך דרוש|מיזג|הרכיב|דיוק בלשון|מדייק)/;

function buildGirsaResult(
  kind: GirsaVariantKind,
  provenance: GirsaVariantProvenance,
  reasonHe: string,
  reasonEn: string,
): GirsaVariantClassification {
  return {
    kind,
    provenance,
    meta: GIRSA_VARIANT_KIND_META[kind],
    provenanceLabelHe:
      provenance === "blind_verified" ? "מאומת עיוור" : "סיווג אלגוריתמי (היוריסטי)",
    provenanceLabelEn:
      provenance === "blind_verified" ? "Blind-Verified" : "Deterministic Heuristic",
    reasonHe,
    reasonEn,
  };
}

/**
 * Classify a quote-vs-source diff into a typed `GirsaVariantKind`, strictly
 * distinguishing blind-verified schema values (`provenance: "blind_verified"`)
 * from deterministic client-side heuristics (`provenance: "deterministic_heuristic"`).
 */
export function classifyGirsaVariantKind(
  diff: DiyukDiffResult | null,
  context?: GirsaVariantContext,
): GirsaVariantClassification | null {
  if (isGirsaVariantKind(context?.explicitKind)) {
    return buildGirsaResult(
      context.explicitKind,
      "blind_verified",
      "סווג ואומת בבדיקה עיוורת מול המקור",
      "Classified and confirmed by blind verification against the canonical source",
    );
  }

  if (diff === null) return null;

  const {
    sharedCount,
    procliticCount,
    authorAddedCount,
    sourceOmittedCount,
    ellipsisCount,
    similarity,
    variantClass,
  } = diff.summary;
  const note = (context?.girsaNoteHe ?? "").trim();

  // Compute span-bounded internal source omissions so surrounding excerpt context
  // (such as Rashi's leading Dibur HaMatchil or trailing continuation clause)
  // is never miscounted as words forgotten from memory.
  let firstSharedQ = -1;
  let lastSharedQ = -1;
  for (let qi = 0; qi < diff.quoteTokens.length; qi++) {
    if (diff.quoteTokens[qi]?.kind === "shared") {
      if (firstSharedQ === -1) firstSharedQ = qi;
      lastSharedQ = qi;
    }
  }
  let leadingAddedQ = 0;
  let trailingAddedQ = 0;
  if (firstSharedQ > 0) {
    for (let qi = 0; qi < firstSharedQ; qi++) {
      if (diff.quoteTokens[qi]?.isEllipsis === false) leadingAddedQ++;
    }
  }
  if (lastSharedQ >= 0 && lastSharedQ + 1 < diff.quoteTokens.length) {
    for (let qi = lastSharedQ + 1; qi < diff.quoteTokens.length; qi++) {
      if (diff.quoteTokens[qi]?.isEllipsis === false) trailingAddedQ++;
    }
  }

  let firstSharedS = -1;
  let lastSharedS = -1;
  for (let si = 0; si < diff.sourceTokens.length; si++) {
    if (diff.sourceTokens[si]?.kind === "shared") {
      if (firstSharedS === -1) firstSharedS = si;
      lastSharedS = si;
    }
  }
  let internalSourceOmittedCount = sourceOmittedCount;
  if (firstSharedS >= 0 && lastSharedS >= firstSharedS) {
    const minBoundS = Math.max(0, firstSharedS - leadingAddedQ);
    const maxBoundS = Math.min(diff.sourceTokens.length - 1, lastSharedS + trailingAddedQ);
    internalSourceOmittedCount = 0;
    for (let si = minBoundS; si <= maxBoundS; si++) {
      const st = diff.sourceTokens[si];
      if (st?.kind === "source_omitted" && !st.isEllipsis) {
        internalSourceOmittedCount++;
      }
    }
  }
  const nonEllipsisQuoteLen = Math.max(0, diff.quoteTokens.length - ellipsisCount);
  const boundedDenom = nonEllipsisQuoteLen + sharedCount + internalSourceOmittedCount;
  const boundedSimilarity =
    boundedDenom > 0 ? (2 * sharedCount) / boundedDenom : similarity;

  // 1. Exact or purely orthographic match with zero content divergence inside the quote span
  if (
    variantClass === "verbatim" ||
    (authorAddedCount === 0 &&
      internalSourceOmittedCount === 0 &&
      ellipsisCount === 0 &&
      procliticCount === 0 &&
      boundedSimilarity >= 0.95)
  ) {
    return buildGirsaResult(
      "exact_match",
      "deterministic_heuristic",
      "התאמה מלאה בין הציטוט לנוסח המקור",
      "Full token alignment between quote and canonical source",
    );
  }

  // 2. Explicit textual-witness note cues point to an alternative girsa
  if (note !== "" && GIRSA_TEXTUAL_WITNESS_NOTE_RE.test(note)) {
    return buildGirsaResult(
      "alternative_girsa",
      "deterministic_heuristic",
      "הערת הגרסה מצביעה על חילוף נוסח או דפוס קדום",
      "Girsa note indicates an alternate textual witness or print edition",
    );
  }

  // 3. Explicit verbal diyuk mismatch or intentional reframe cues
  if (
    (context?.hasVerbalDiyuk === true && context.diyukPhraseInSefaria === false) ||
    (note !== "" && INTENTIONAL_REFRAME_NOTE_RE.test(note)) ||
    (context?.usageRole === "diyuk_wording" && authorAddedCount > 0 && sharedCount >= 2)
  ) {
    return buildGirsaResult(
      "intentional_reframe",
      "deterministic_heuristic",
      "השינוי בלשון מופיע סביב דיוק מילולי או ניסוח דרושי",
      "Wording shift centers on a verbal diyuk or homiletic reframing",
    );
  }

  // 4a. Complete quote alignment with only 1-2 proclitic prefix swaps (e.g. `במרוצתם` vs `למרוצתם`)
  if (
    authorAddedCount === 0 &&
    internalSourceOmittedCount === 0 &&
    ellipsisCount === 0 &&
    procliticCount >= 1 &&
    procliticCount <= 2 &&
    sharedCount >= 3
  ) {
    return buildGirsaResult(
      "alternative_girsa",
      "deterministic_heuristic",
      "חילוף אות שימוש מקומי בתוך ציטוט מדויק",
      "Localized proclitic prefix variant within an otherwise verbatim quote",
    );
  }

  // 4b. Compact 1-2 word localized lexical swap inside a closely aligned quote
  if (
    authorAddedCount >= 1 &&
    authorAddedCount <= 2 &&
    internalSourceOmittedCount >= 1 &&
    internalSourceOmittedCount <= 2 &&
    sharedCount >= 2 &&
    boundedSimilarity >= 0.6
  ) {
    return buildGirsaResult(
      "alternative_girsa",
      "deterministic_heuristic",
      "חילוף מילולי מקומי בתוך ציטוט קרוב למקור",
      "Localized 1–2 word lexical substitution within a closely aligned quote",
    );
  }

  // 5. Broader paraphrase, ellipsis condensation, or memory quotation
  return buildGirsaResult(
    "memory_paraphrase",
    "deterministic_heuristic",
    ellipsisCount > 0
      ? "ציטוט מקוצר או מדלג מזיכרון"
      : "ציטוט חופשי או פראפרזה מזיכרון",
    ellipsisCount > 0
      ? "Abbreviated or elided citation from memory"
      : "Free paraphrase or memory-based quotation",
  );
}
