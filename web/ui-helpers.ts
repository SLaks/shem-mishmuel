/**
 * Pure, zero-DOM UI helpers shared by the web frontend and Node unit tests
 * (`tests/js/ui-helpers.test.ts`).
 */

import { isPlainRecord } from "./hebrew-text.ts";
import lexicon from "./matching-lexicon.json" with { type: "json" };

export { isPlainRecord };

export const EXTERNAL_REF_PREFIXES: readonly string[] = lexicon.taxonomy.external_ref_prefixes;

export const HEB_NIGHT_MAP: Readonly<Record<string, number>> = {
  "א": 1,
  "ב": 2,
  "ג": 3,
  "ד": 4,
  "ה": 5,
  "ו": 6,
  "ז": 7,
  "ח": 8,
};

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

export type SealStatus = "deterministic" | "blind" | "unconfirmed" | "unavailable";

export interface CitationAvailabilityFields {
  readonly source_text_available?: boolean | null;
  readonly source_provider?: string | null;
  readonly verification?: {
    readonly status?: string | null;
    readonly method?: string | null;
  } | null;
  readonly canonical_excerpt_he?: string | null;
}

export type Numbered<T> = T & { _num: number };

/**
 * Render a positive integer as Hebrew numerals with geresh / gershayim
 * (`1 -> א׳`, `15 -> ט״ו`, `115 -> קט״ו`). Non-positive, non-finite, and
 * fractional inputs are truncated; anything below 1 renders as `""`
 * (fractions previously spun forever in the subtraction loop).
 */
function formatSub1000GematriaLetters(value: number): string {
  let rem = value;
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
  return out;
}

function renderGematria(n: unknown, punctuate: boolean): string {
  const num = Number(n);
  if (!Number.isFinite(num)) return "";
  const whole = Math.trunc(num);
  if (whole < 1) return "";
  if (whole >= 10_000) return String(whole);
  const thousands = Math.trunc(whole / 1000);
  const rem = whole % 1000;
  let prefix = "";
  if (thousands > 0) {
    const thLetters = formatSub1000GematriaLetters(thousands);
    prefix = punctuate ? `${thLetters}׳` : thLetters;
    if (rem === 0) return prefix;
  }
  const out = formatSub1000GematriaLetters(rem);
  if (!punctuate) {
    return `${prefix}${out}`;
  }
  return out.length === 1
    ? `${prefix}${out}׳`
    : `${prefix}${out.slice(0, -1)}״${out.slice(-1)}`;
}

/**
 * Render a positive integer (`1..9999`) as Hebrew numerals with geresh / gershayim
 * (`1 -> א׳`, `15 -> ט״ו`, `115 -> קט״ו`). Single-parameter signature so `.map(intToGematria)` is safe.
 */
export function intToGematria(n: unknown): string {
  return renderGematria(n, true);
}

/**
 * Render a positive integer (`1..9999`) as bare unpunctuated Hebrew gematria letters
 * (`1 -> א`, `15 -> טו`), used by compact footnote badges.
 */
export function intToGematriaLetters(n: unknown): string {
  return renderGematria(n, false);
}

/** Return the trimmed URL only when it is an absolute `http(s)://` URL; otherwise `""`. */
export function safeHttpUrl(url: unknown): string {
  if (typeof url !== "string" || !url) return "";
  const trimmed = url.trim();
  return /^https?:\/\//i.test(trimmed) ? trimmed : "";
}

/**
 * Strip a known external-provider prefix (`Wikisource:`, `Dicta:` ...).
 * Returns `""` for empty input and `null` when no known prefix matches.
 */
export function stripExtPrefix(sref: string | null | undefined): string | null {
  if (!sref) return "";
  for (const pref of EXTERNAL_REF_PREFIXES) {
    if (sref.startsWith(pref)) return sref.slice(pref.length);
  }
  return null;
}

/**
 * Return `true` when `sref` begins with any non-Sefaria external provider prefix
 * (`External:`, `Otzaria:`, `Wikisource:`, `Dicta:`, `Curated:`, etc. from `EXTERNAL_REF_PREFIXES`).
 */
export function isExternalRef(sref: string | null | undefined): boolean {
  if (!sref) return false;
  return stripExtPrefix(sref) !== null;
}

/** Prefer the Hebrew display ref (with canonical Hebrew year display); otherwise show the Sefaria ref minus any external prefix. */
export function formatRefUi(
  sefariaRef: string | null | undefined,
  displayRefHe: string | null | undefined,
): string {
  if (displayRefHe) return formatHebrewYearDisplay(displayRefHe);
  if (!sefariaRef) return "";
  const rawKey = stripExtPrefix(sefariaRef);
  return rawKey ?? sefariaRef;
}

/** True when a citation has no displayable source excerpt (unavailable / marked circle / blank). */
export function isSourceTextUnavailable(cit: CitationAvailabilityFields | null | undefined): boolean {
  if (!cit) return false;
  return (
    cit.source_text_available === false ||
    cit.source_provider === "unavailable" ||
    cit.verification?.status === "unconfirmed_marked_circle" ||
    !(cit.canonical_excerpt_he || "").trim()
  );
}

/** Resolve 4-state Verification Seal status (`deterministic` | `blind` | `unconfirmed` | `unavailable`). */
export function getCitationSealStatus(
  cit: CitationAvailabilityFields | null | undefined,
): SealStatus {
  if (!cit) return "unconfirmed";
  if (isSourceTextUnavailable(cit)) return "unavailable";
  if (
    cit.verification?.status === "unconfirmed" ||
    cit.verification?.status === "unconfirmed_marked_circle"
  ) {
    return "unconfirmed";
  }
  if (cit.verification?.method === "deterministic_ngram") return "deterministic";
  return "blind";
}

/** Attach 1-based footnote numbers (`_num`) to a maamar's citations in document order. */
export function getNumberedCitations<T extends object>(
  maamar: { readonly citations?: readonly T[] | null } | null | undefined,
): Numbered<T>[] {
  return (maamar?.citations ?? []).map((c, idx) => ({ ...c, _num: idx + 1 }));
}

/** Resolve a `?footnote=` URL param as either a 1-based footnote number or a `citation_id`. */
export function resolveCitationParam<T extends { readonly _num: number; readonly citation_id?: string }>(
  numberedCits: readonly T[],
  param: string | number | null | undefined,
): T | null {
  if (param === null || param === undefined || param === "" || param === 0) return null;
  const s = String(param).trim();
  if (!s) return null;
  if (/^[1-9]\d*$/.test(s)) {
    const num = Number(s);
    return numberedCits.find((c) => c._num === num) ?? null;
  }
  return numberedCits.find((c) => c.citation_id === s) ?? null;
}

/**
 * Infer which per-section audit shard holds `auditId`.
 * Returns `"global"` for canary / theme / topic audits and `null` when unknown.
 */
export function inferAuditSectionFromId(auditId: string | null | undefined): string | null {
  const aid = (auditId || "").trim();
  if (
    !aid ||
    aid.includes("canary") ||
    aid.includes("-cnry-") ||
    aid.startsWith("aud-thm-") ||
    aid.startsWith("aud-top-")
  ) {
    return "global";
  }
  const m = /^(?:aud|audit)-(?:cit(?:-(?:cue|iv|vag))?|par|sref)-([a-z0-9-]+?)-\d{4}-\d{2}\b/.exec(aid);
  return m?.[1] ?? null;
}

/**
 * Format Hebrew calendar years using traditional euphemistic letter order
 * (matching the Piotrkow first edition of Shem MiShmuel and user-specified forms):
 *   `תר"ע` -> `עת"ר`, `תרע"ב` -> `תער"ב`,
 *   `תרע"ז` / `תער"ז` -> `עזר"ת`, `תרע"ט` / `תער"ט` -> `עטר"ת`,
 *   `תרצ"ח` -> `תרח"ץ`, plus `תרע"א`..`תרע"ח` -> `תער"א`..`תער"ח`.
 * Preserves the original quote glyph (`"` or `״`) and leaves non-year words intact.
 */
export function formatHebrewYearDisplay(text: string | null | undefined): string {
  if (text === null || text === undefined || text === "") return "";
  return text
    .replace(/(?<![א-ת])([בלמשוה]?)תר(["״”])ע(?![א-ת])/g, "$1עת$2ר")
    .replace(/(?<![א-ת])([בלמשוה]?)(?:תרע|תער)(["״”])ז(?![א-ת])/g, "$1עזר$2ת")
    .replace(/(?<![א-ת])([בלמשוה]?)(?:תרע|תער)(["״”])ט(?![א-ת])/g, "$1עטר$2ת")
    .replace(/(?<![א-ת])([בלמשוה]?)תרצ(["״”])ח(?![א-ת])/g, "$1תרח$2ץ")
    .replace(/(?<![א-ת])([בלמשוה]?)תרע(["״”])([א-ח])(?![א-ת])/g, "$1תער$2$3")
    .replace(/(?<![א-ת"״”])(?:תרעז|תערז)(?![א-ת"״”])/g, "עזרת")
    .replace(/(?<![א-ת"״”])(?:תרעט|תערט)(?![א-ת"״”])/g, "עטרת")
    .replace(/(?<![א-ת"״”])תרצח(?![א-ת"״”])/g, "תרחץ")
    .replace(/(?<![א-ת"״”])תרע([א-ח])(?![א-ת"״”])/g, "תער$1");
}

/**
 * Convert a numeric Hebrew calendar year (`5001..5999`, e.g., `5670..5686`) into its
 * traditional Hebrew display form (`עת״ר..תרפ״ו`). Non-5000s positive integers
 * (such as CE years like `1910`) are returned as `String(num)`.
 */
export function formatNumericHebrewYear(yearNum: number | string | null | undefined): string {
  if (yearNum === null || yearNum === undefined || yearNum === "") return "";
  const num = Number(yearNum);
  if (!Number.isFinite(num)) return "";
  const trunc = Math.trunc(num);
  if (trunc <= 0) return "";
  if (trunc >= 5001 && trunc <= 5999) {
    return formatHebrewYearDisplay(intToGematria(trunc - 5000));
  }
  return String(trunc);
}

const SPECIAL_PARSHA_OCCASIONS: readonly (readonly [string, string])[] = [
  ["שקלים", "פרשת שקלים"],
  ["זכור", "פרשת זכור"],
  ["פרה", "פרשת פרה"],
  ["החודש", "פרשת החודש"],
  ["שבת הגדול", "שבת הגדול"],
  ["שבת חזון", "שבת חזון"],
  ["שבת נחמו", "שבת נחמו"],
];

/**
 * Translates Hebrew liturgical/year occasion labels (e.g. `שנת תרע"ב. מוצש"ק ליל ב'`,
 * `יום א' דר"ח טבת`, `זאת חנוכה בסעודה`, `שלישי למילה`) into crisp English UI labels
 * while keeping Hebrew Parsha/Moed and Hebrew year names across both `he` and `en`.
 */
export function formatOccasionLabel(
  labelHe: string,
  yearNum?: number | null,
  yearHe = "",
  lang = "he",
): string {
  if (lang !== "en") return formatHebrewYearDisplay(labelHe);
  const raw = (labelHe || "").trim();
  const yrDisp = yearHe
    ? formatHebrewYearDisplay(yearHe)
    : yearNum !== null && yearNum !== undefined && yearNum !== 0
      ? formatNumericHebrewYear(yearNum)
      : "";
  if (!raw) return yrDisp ? `Year ${yrDisp}` : "";

  if (raw.includes('לב"מ של בני')) {
    return yrDisp ? `${yrDisp} · Brit Milah of the Author's Son` : "Brit Milah of the Author's Son";
  }
  if (raw.includes("שלישי למילה")) {
    return yrDisp ? `${yrDisp} · 3rd Day After Brit Milah` : "3rd Day After Brit Milah";
  }

  const parts: string[] = [];
  const hasExplicitYear = raw.includes("שנת");
  const yearPartCount = hasExplicitYear && yrDisp ? 1 : 0;
  if (yearPartCount > 0) {
    parts.push(yrDisp);
  }

  if (raw.includes("וישב ושבת חנוכה")) {
    parts.push("וישב ושבת חנוכה");
  } else if (raw.includes("שבת חנוכה")) {
    parts.push("שבת חנוכה");
  }

  if (raw.includes("זאת חנוכה בסעודה")) {
    parts.push("זאת חנוכה (Festive Meal)");
  } else if (raw.includes("זאת חנוכה")) {
    parts.push("זאת חנוכה");
  }

  if (/יום\s*א['׳]\s*דר["״]ח\s*טבת/.test(raw)) {
    parts.push("יום א׳ דר״ח טבת");
  } else if (/יום\s*ב['׳]\s*דר["״]ח\s*טבת/.test(raw)) {
    parts.push("יום ב׳ דר״ח טבת");
  } else if (/ר["״]ח\s*טבת|ראש\s*חודש\s*טבת/.test(raw)) {
    parts.push("ראש חודש טבת");
  }

  if (/מוצש["״]ק|מוצשב["״]ק|מוש["״]ק/.test(raw)) {
    parts.push("Motzaei Shabbos");
  } else if (/עש["״]ק|ערב\s*שבת/.test(raw)) {
    parts.push("Erev Shabbos");
  }

  const nightMatch = /ליל\s*([א-ח])['׳]/.exec(raw);
  const nightLetter = nightMatch?.[1];
  const nightNumber = nightLetter !== undefined ? HEB_NIGHT_MAP[nightLetter] : undefined;
  if (nightNumber !== undefined) {
    parts.push(`Night ${String(nightNumber)}`);
  }

  for (const [hebP, displayP] of SPECIAL_PARSHA_OCCASIONS) {
    if (raw.includes(hebP)) parts.push(displayP);
  }

  // Only the year itself was recognized (or nothing at all): fall back to a generic label.
  // (Comparing against `yearPartCount` keeps `שנת ... שבת חנוכה` without a known year from
  // being mistaken for a year-only label and leaking the raw Hebrew into the English UI.)
  if (parts.length === yearPartCount) {
    if (raw.endsWith("חנוכה") && !raw.includes("שבת") && !raw.includes("זאת")) {
      return yrDisp ? `${yrDisp} · חנוכה` : "חנוכה";
    }
    return yrDisp ? `Year ${yrDisp}` : raw;
  }

  return parts.join(" · ");
}
