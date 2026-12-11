/**
 * Pure, zero-DOM formatting and normalization helpers for the typed web layer.
 */

import type { CitationAvailabilityFields } from "../../ui-helpers.js";

export const EXTERNAL_REF_PREFIXES: readonly string[] = [
  "External:",
  "Wikisource:",
  "JewishBooks:",
  "Dicta:",
  "Otzaria:",
  "HebrewBooks:",
  "ChabadLibrary:",
  "Daat:",
  "BenYehuda:",
  "OpenSiddur:",
  "Tashma:",
  "Curated:",
];

const GEMATRIA_VALUES: readonly (readonly [number, string])[] = [
  [400, "ת"],
  [300, "ש"],
  [200, "ר"],
  [100, "ק"],
  [90, "צ"],
  [80, "פ"],
  [70, "ע"],
  [60, "ס"],
  [50, "נ"],
  [40, "מ"],
  [30, "ל"],
  [20, "כ"],
  [10, "י"],
  [9, "ט"],
  [8, "ח"],
  [7, "ז"],
  [6, "ו"],
  [5, "ה"],
  [4, "ד"],
  [3, "ג"],
  [2, "ב"],
  [1, "א"],
];

const HEBREW_DIACRITICS_RE = /[\u0591-\u05BD\u05BF-\u05C7]/g;

/**
 * Render a positive integer as Hebrew numerals with geresh / gershayim
 * (`1 -> א׳`, `15 -> ט״ו`, `115 -> קט״ו`). Non-positive, non-finite, and
 * fractional inputs are truncated; anything below 1 renders as `""`.
 */
export function intToGematria(n: unknown): string {
  const num = Number(n);
  if (!Number.isFinite(num)) return "";
  let rem = Math.trunc(num);
  if (rem < 1) return "";
  let out = "";
  while (rem > 0) {
    if (rem === 15) {
      out += "טו";
      break;
    }
    if (rem === 16) {
      out += "טז";
      break;
    }
    for (const [v, ch] of GEMATRIA_VALUES) {
      if (rem >= v) {
        out += ch;
        rem -= v;
        break;
      }
    }
  }
  return out.length === 1 ? `${out}׳` : `${out.slice(0, -1)}״${out.slice(-1)}`;
}

/** Return the trimmed URL only when it is an absolute `http(s)://` URL; otherwise `""`. */
export function safeHttpUrl(url: unknown): string {
  if (typeof url !== "string" || !url) return "";
  const trimmed = url.trim();
  return /^https?:\/\//i.test(trimmed) ? trimmed : "";
}

/**
 * Strip a known external-provider prefix (`Wikisource:`, `Dicta:`, ...).
 * Returns `""` for empty input and `null` when no known prefix matches.
 */
export function stripExtPrefix(sref: string | null | undefined): string | null {
  if (!sref) return "";
  for (const pref of EXTERNAL_REF_PREFIXES) {
    if (sref.startsWith(pref)) return sref.slice(pref.length);
  }
  return null;
}

/** Strip Hebrew cantillation marks and nikud while preserving maqaf (`U+05BE`). */
export function stripNikudStr(str: string | null | undefined): string {
  if (!str) return "";
  return str.replace(HEBREW_DIACRITICS_RE, "");
}

/** Escape an arbitrary identifier for safe use inside a CSS attribute or ID selector. */
export function cssEscapeId(id: string): string {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(id);
  }
  return id.replace(/["\\]/g, "\\$&");
}

/** True when a citation has no displayable source excerpt (unavailable / marked circle / blank). */
export function isSourceTextUnavailable(
  cit: CitationAvailabilityFields | null | undefined,
): boolean {
  if (!cit) return false;
  return (
    cit.source_text_available === false ||
    cit.source_provider === "unavailable" ||
    cit.verification?.status === "unconfirmed_marked_circle" ||
    !(cit.canonical_excerpt_he || "").trim()
  );
}
