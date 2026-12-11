/**
 * Type declarations for `citation-highlight.js` (zero-DOM ES module).
 *
 * Span inputs are typed as `unknown` on purpose: they come straight from
 * corpus JSON (`quote_spans`, `diyuk_check.diyuk_span`) and are validated,
 * clamped, and normalized at runtime.
 */

/** A normalized, half-open `[start, end)` character span. */
export interface ExcerptSpan {
  start: number;
  end: number;
}

/** Contiguous formatted slice within a highlighted citation excerpt. */
export interface ExcerptHighlightRun {
  readonly text: string;
  readonly isQuote: boolean;
  readonly isDiyuk: boolean;
}

export interface HighlightOptions {
  /** Raw `[start, end]` tuples or `{ start, end }` objects. */
  readonly quoteSpans?: unknown;
  /** Raw `[start, end]` tuple or `{ start, end }` object. */
  readonly diyukSpan?: unknown;
}

export function normalizeExcerptSpans(rawSpans: unknown, maxLen: number): ExcerptSpan[];

export function normalizeDiyukSpan(rawSpan: unknown, maxLen: number): ExcerptSpan | null;

export function buildExcerptHighlightRuns(
  rawExcerpt: string | null | undefined,
  options?: HighlightOptions | null,
): ExcerptHighlightRun[];

export function buildCenteredExcerptPreviewRuns(
  rawExcerpt: string | null | undefined,
  options?: HighlightOptions | null,
  maxChars?: number,
): ExcerptHighlightRun[];
