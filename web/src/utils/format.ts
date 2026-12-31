/**
 * Pure, zero-DOM formatting and normalization helpers for the typed web layer.
 */

import {
  clampNumber,
  getDisplaySegmentText,
  isHebrewCombiningMark,
  stripNikud as stripNikudStr,
} from "../../hebrew-text.ts";
import {
  EXTERNAL_REF_PREFIXES,
  formatHebrewYearDisplay,
  formatNumericHebrewYear,
  intToGematria,
  isExternalRef,
  isPlainRecord,
  isSourceTextUnavailable,
  safeHttpUrl,
  stripExtPrefix,
  type CitationAvailabilityFields,
} from "../../ui-helpers.ts";

export { getDisplaySegmentText };

export {
  EXTERNAL_REF_PREFIXES,
  formatHebrewYearDisplay,
  formatNumericHebrewYear,
  intToGematria,
  isExternalRef,
  isPlainRecord,
  isSourceTextUnavailable,
  safeHttpUrl,
  stripExtPrefix,
  stripNikudStr,
  type CitationAvailabilityFields,
};

/** Escape an arbitrary identifier for safe use inside a CSS attribute or ID selector. */
export function cssEscapeId(id: string): string {
  const cssApi = (globalThis as { readonly CSS?: { readonly escape?: (val: string) => string } }).CSS;
  if (cssApi !== undefined && typeof cssApi.escape === "function") {
    return cssApi.escape(id);
  }
  return id.replace(/["\\]/g, "\\$&");
}

const FORBIDDEN_SEFARIA_URLS: ReadonlySet<string> = new Set([
  "https://www.sefaria.org/texts",
  "https://www.sefaria.org/texts/",
  "https://sefaria.org/texts",
  "https://sefaria.org/texts/",
]);

const SEFARIA_SAFE_PATH_CHAR_RE = /[A-Za-z0-9_.,;'\-()/]/;

const EXTERNAL_PREFIX_LC: readonly string[] = EXTERNAL_REF_PREFIXES.map((p) =>
  p.toLowerCase(),
);

function hasExternalPrefixPath(rawPath: string): boolean {
  let decoded: string;
  try {
    decoded = decodeURIComponent(rawPath);
  } catch {
    decoded = rawPath.replace(/%3A/gi, ":");
  }
  const low = decoded.toLowerCase();
  return EXTERNAL_PREFIX_LC.some((pref) => low.startsWith(pref));
}

/**
 * Validate an explicit external URL and normalize Sefaria URLs (`:`/`%3A` -> `.`,
 * spaces/`%20` -> `_`, `www.sefaria.org` host), rejecting forbidden `/texts`
 * fallback links and external-prefix pseudo-refs.
 */
export function normalizeExternalUrl(explicitUrl: string | null | undefined): string {
  const safeExplicit = safeHttpUrl(explicitUrl);
  if (safeExplicit === "") return "";
  if (FORBIDDEN_SEFARIA_URLS.has(safeExplicit.toLowerCase())) {
    return "";
  }
  try {
    const parsed = new URL(safeExplicit);
    const host = parsed.hostname.toLowerCase();
    if (host === "www.sefaria.org" || host === "sefaria.org") {
      parsed.hostname = "www.sefaria.org";
      const rawPath = parsed.pathname.slice(1);
      if (rawPath === "" || /^texts\/?$/i.test(rawPath)) return "";
      if (hasExternalPrefixPath(rawPath)) {
        return "";
      }
      parsed.pathname =
        "/" +
        rawPath
          .replace(/%3A/gi, ".")
          .replace(/:/g, ".")
          .replace(/%2C/gi, ",")
          .replace(/%27/gi, "'")
          .replace(/%20/gi, "_")
          .replace(/ /g, "_");
      return parsed.href;
    }
    return safeExplicit;
  } catch {
    return "";
  }
}

/**
 * Convert a Sefaria ref (or normalize an explicit URL) into a working
 * `https://www.sefaria.org/...` link.
 *
 * - Rejects non-Sefaria external prefixes (`External:`, `Dicta:`, `Otzaria:`, `Wikisource:`, etc.)
 *   and generic `/texts` fallback URLs.
 * - Normalizes spaces to `_` and colons (`:` / `%3A`) to `.` to match Sefaria's canonical URL format.
 */
export function toSefariaUrl(
  sefariaRef: string | null | undefined,
  explicitUrl?: string | null,
): string {
  if (explicitUrl !== undefined && explicitUrl !== null && explicitUrl.trim() !== "") {
    return normalizeExternalUrl(explicitUrl);
  }

  const trimmed = (sefariaRef ?? "").trim();
  if (trimmed === "") return "";
  if (stripExtPrefix(trimmed) !== null || hasExternalPrefixPath(trimmed)) return "";

  const normalized = trimmed.replace(/\s+/g, "_").replace(/:/g, ".");
  let encoded = "";
  for (const ch of normalized) {
    encoded += SEFARIA_SAFE_PATH_CHAR_RE.test(ch) ? ch : encodeURIComponent(ch);
  }
  const candidate = `https://www.sefaria.org/${encoded}`;
  return FORBIDDEN_SEFARIA_URLS.has(candidate.toLowerCase()) ? "" : candidate;
}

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
  while (end > 0 && isHebrewCombiningMark(trimmed[end] ?? "")) {
    end -= 1;
  }
  // If maxLen landed inside the very first consonant+nikud cluster, advance past cluster 0 so at least one glyph remains.
  if (end === 0 && trimmed.length > 0) {
    end = 1;
    while (end < trimmed.length && isHebrewCombiningMark(trimmed[end] ?? "")) {
      end += 1;
    }
  }
  const slice = trimmed.slice(0, end);
  const lastSpace = slice.lastIndexOf(" ");
  const cut = lastSpace >= Math.floor(maxLen * 0.6) ? slice.slice(0, lastSpace) : slice;
  return `${cut.replace(/[\s,;:.־-]+$/u, "")}…`;
}

export interface OverlapScoreCitationLike {
  readonly verification?:
    | {
        readonly accuracy_scores?:
          | {
              readonly dimensions?:
                | {
                    readonly lexical_fidelity?: number | null | undefined;
                  }
                | null
                | undefined;
            }
          | null
          | undefined;
      }
    | null
    | undefined;
}

export interface OverlapScoreAuditLike {
  readonly deterministic_checks?:
    | {
        readonly ngram_jaccard_overlap?: number | null | undefined;
      }
    | null
    | undefined;
}

/**
 * Compute localized deterministic overlap percentage `[0..100]`, guarding against
 * legacy bag-of-words unigram recall values (`1.0` = `100%`) when localized
 * `accuracy_scores.dimensions.lexical_fidelity` is materially lower.
 */
export function computeCitationOverlapPct(
  citation: OverlapScoreCitationLike | null | undefined,
  audit: OverlapScoreAuditLike | null | undefined,
): number {
  const rawAuditOv = audit?.deterministic_checks?.ngram_jaccard_overlap;
  const hasValidAuditOv = typeof rawAuditOv === "number" && Number.isFinite(rawAuditOv);
  const lexFid = citation?.verification?.accuracy_scores?.dimensions?.lexical_fidelity;
  let effective = hasValidAuditOv ? rawAuditOv : 0;
  if (typeof lexFid === "number" && Number.isFinite(lexFid)) {
    if (!hasValidAuditOv || effective > lexFid + 0.15) {
      effective = lexFid;
    }
  }
  return clampNumber(Math.round(effective * 100), 0, 100);
}
