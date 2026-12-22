/**
 * Type declarations for `ui-helpers.js` (pure, zero-DOM helpers shared by the web frontend).
 */

export const EXTERNAL_REF_PREFIXES: readonly string[];
export const HEB_NIGHT_MAP: Readonly<Record<string, number>>;

export function intToGematria(n: unknown): string;
export function safeHttpUrl(url: unknown): string;
export function stripExtPrefix(sref: string | null | undefined): string | null;
export function formatRefUi(sefariaRef: string | null | undefined, displayRefHe: string | null | undefined): string;

export interface CitationAvailabilityFields {
  readonly source_text_available?: boolean | null;
  readonly source_provider?: string | null;
  readonly verification?: { readonly status?: string | null } | null;
  readonly canonical_excerpt_he?: string | null;
}

export function isSourceTextUnavailable(cit: CitationAvailabilityFields | null | undefined): boolean;

export type Numbered<T> = T & { _num: number };

export function getNumberedCitations<T extends object>(
  maamar: { readonly citations?: readonly T[] | null } | null | undefined,
): Numbered<T>[];

export function resolveCitationParam<T extends { readonly _num: number; readonly citation_id?: string }>(
  numberedCits: readonly T[],
  param: string | number | null | undefined,
): T | null;

export function inferAuditSectionFromId(auditId: string | null | undefined): string | null;

export function formatHebrewYearDisplay(text: string | null | undefined): string;

export function formatNumericHebrewYear(yearNum: number | string | null | undefined): string;

export function formatOccasionLabel(
  labelHe: string,
  yearNum?: number | null,
  yearHe?: string,
  lang?: string,
): string;
