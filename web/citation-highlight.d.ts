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

/** HTML-escaping function applied to every rendered text segment. */
export type EscapeFn = (str: string) => string;

export interface HighlightOptions {
  /** Raw `[start, end]` tuples or `{ start, end }` objects. */
  readonly quoteSpans?: unknown;
  /** Raw `[start, end]` tuple or `{ start, end }` object. */
  readonly diyukSpan?: unknown;
}

export function normalizeExcerptSpans(rawSpans: unknown, maxLen: number): ExcerptSpan[];

export function normalizeDiyukSpan(rawSpan: unknown, maxLen: number): ExcerptSpan | null;

export function highlightCitationExcerpt(
  rawExcerpt: string | null | undefined,
  options?: HighlightOptions | null,
  escFn?: EscapeFn,
): string;

export function buildCenteredExcerptPreview(
  rawExcerpt: string | null | undefined,
  options?: HighlightOptions | null,
  escFn?: EscapeFn,
  maxChars?: number,
): string;
