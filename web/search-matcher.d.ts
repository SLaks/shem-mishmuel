/**
 * Type declarations for `search-matcher.js` (unified Sefer / Topic / Citation
 * matcher mirroring Python `smlib.hebrew_norm.norm_search_text`).
 */

export type SearchDomain = "all" | "sefer" | "sources" | "toc" | "topic";

export interface NormSearchOptions {
  readonly expandAbbr?: boolean;
  readonly normalizeDivine?: boolean;
  readonly foldFinalsOpt?: boolean;
}

export interface DomainOptions {
  readonly domain?: SearchDomain;
}

export interface ExpandedQuery {
  rawLower: string;
  rawQuotesNorm: string;
  normPhrase: string;
  altPhrases: string[];
  /** One equivalence set of normalized surface forms per content token. */
  tokenGroups: Set<string>[];
}

export interface FullTextMatch {
  score: number;
  /** Raw (diacritic-bearing) start offset into the source text. */
  matchStart: number;
  /** Raw (diacritic-bearing) exclusive end offset into the source text. */
  matchEnd: number;
}

export function stripDiacriticsOnly(str: string | null | undefined): string;
export function normSearchHebrew(str: string | null | undefined, opts?: NormSearchOptions): string;
export function skeletonVavYod(text: string): string;
export function expandQueryTerms(rawQuery: string, options?: DomainOptions): ExpandedQuery;
export function matchesQuery(
  fields: string | readonly (string | null | undefined)[],
  query: string,
  options?: DomainOptions,
): boolean;
export function findFullTextMatch(sourceRaw: string, rawQuery: string): FullTextMatch | null;
