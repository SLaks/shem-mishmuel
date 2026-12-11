/**
 * Pure, zero-DOM formatting and normalization helpers for the typed web layer.
 */

export {
  EXTERNAL_REF_PREFIXES,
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
