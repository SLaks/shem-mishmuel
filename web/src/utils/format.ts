/**
 * Pure, zero-DOM formatting and normalization helpers for the typed web layer.
 */

export {
  EXTERNAL_REF_PREFIXES,
  formatHebrewYearDisplay,
  intToGematria,
  isSourceTextUnavailable,
  safeHttpUrl,
  stripExtPrefix,
  type CitationAvailabilityFields,
} from "../../ui-helpers.js";

const HEBREW_DIACRITICS_RE = /[\u0591-\u05BD\u05BF-\u05C7]/g;

/** Strip Hebrew cantillation marks and nikud while preserving maqaf (`U+05BE`). */
export function stripNikudStr(str: string | null | undefined): string {
  if (!str) return "";
  return str.replace(HEBREW_DIACRITICS_RE, "");
}

/** Escape an arbitrary identifier for safe use inside a CSS attribute or ID selector. */
export function cssEscapeId(id: string): string {
  const cssApi = (globalThis as { readonly CSS?: { readonly escape?: (val: string) => string } }).CSS;
  if (cssApi !== undefined && typeof cssApi.escape === "function") {
    return cssApi.escape(id);
  }
  return id.replace(/["\\]/g, "\\$&");
}

const COMBINING_HEBREW_MARK_RE = /[\u0591-\u05BD\u05BF-\u05C7]/;

/**
 * Truncate pointed Hebrew/mixed text cleanly at a word boundary without
 * splitting combining nikud/cantillation marks from their base consonant.
 */
export function truncateAtWordBoundary(
  text: string | null | undefined,
  maxLen: number,
): string {
  const trimmed = (text ?? "").trim();
  if (maxLen <= 0 || trimmed.length <= maxLen) return trimmed;

  let end = maxLen;
  // Never leave trailing combining marks detached or cut in the middle of a mark cluster.
  while (end > 0 && COMBINING_HEBREW_MARK_RE.test(trimmed[end] ?? "")) {
    end -= 1;
  }
  const slice = trimmed.slice(0, end);
  const lastSpace = slice.lastIndexOf(" ");
  const snapped =
    lastSpace >= Math.floor(maxLen * 0.5)
      ? slice.slice(0, lastSpace).trimEnd()
      : slice.replace(/[\u0591-\u05BD\u05BF-\u05C7]+$/, "").trimEnd();
  return snapped !== "" ? `${snapped}…` : trimmed.slice(0, maxLen);
}
