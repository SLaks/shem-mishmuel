import { useCallback, useMemo, useState } from "react";
import type { UiStrings } from "../../i18n/strings.ts";
import { resolveCitationChronologyTier } from "../../lib/apparatusV2.ts";
import {
  CHRONOLOGY_TIER_LABELS,
  type ChronologyTier,
} from "../../lib/graphQuery.ts";
import { inferHistoricalEra, type HistoricalEraId } from "../../lib/crossYearMatrix.ts";
import type { UiLang } from "../../types/corpus.ts";
import { stripNikudStr } from "../../utils/format.ts";

export type TopicsSortMode = "default" | "count" | "alpha" | "chrono";
export type TopicsDensityMode = "detailed" | "compact";

export interface GroupByOption {
  readonly id: string;
  readonly label: string;
}

export interface CollapsibleSectionState {
  readonly collapsedSections: ReadonlySet<string>;
  readonly toggleSection: (id: string) => void;
  readonly expandSection: (id: string) => void;
  readonly showCollapseAll: boolean;
  readonly areAllCollapsed: boolean;
  readonly toggleCollapseAll: () => void;
}

/**
 * Manage collapsible category section state with automatic reset when `resetKey`
 * changes (e.g. switching subtab or mode). Never calls `setState` in an Effect.
 */
export function useCollapsibleCategories(
  sectionIds: readonly string[],
  resetKey: string,
  initialCollapsedIds?: readonly string[],
): CollapsibleSectionState {
  const [prevResetKey, setPrevResetKey] = useState(resetKey);
  const [collapsedSections, setCollapsedSections] = useState<ReadonlySet<string>>(
    () => new Set(initialCollapsedIds ?? []),
  );

  if (prevResetKey !== resetKey) {
    setPrevResetKey(resetKey);
    setCollapsedSections(new Set(initialCollapsedIds ?? []));
  }

  const toggleSection = useCallback((id: string): void => {
    setCollapsedSections((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const expandSection = useCallback((id: string): void => {
    setCollapsedSections((prev) => {
      if (!prev.has(id)) return prev;
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
  }, []);

  const showCollapseAll = sectionIds.length > 1;
  const areAllCollapsed = useMemo(
    () => showCollapseAll && sectionIds.every((id) => collapsedSections.has(id)),
    [collapsedSections, sectionIds, showCollapseAll],
  );

  const toggleCollapseAll = useCallback((): void => {
    setCollapsedSections((prev) => {
      const next = new Set(prev);
      if (areAllCollapsed) {
        for (const id of sectionIds) next.delete(id);
      } else {
        for (const id of sectionIds) next.add(id);
      }
      return next;
    });
  }, [areAllCollapsed, sectionIds]);

  return {
    collapsedSections,
    toggleSection,
    expandSection,
    showCollapseAll,
    areAllCollapsed,
    toggleCollapseAll,
  };
}

/**
 * Hide a single collapsible section header whenever the user filtered to a single
 * category whose pill label exactly matches that section heading.
 */
export function shouldHideSingleMatchedHeader(
  visibleSectionCount: number,
  activeFilterLabel: string | null,
  sectionHeading: string,
): boolean {
  if (visibleSectionCount !== 1 || activeFilterLabel === null) return false;
  return activeFilterLabel.trim() === sectionHeading.trim();
}

/**
 * Resolve a reliable Chronology Tier bucket (`T1..T7`) for any source reference
 * or display label using the canonical `isLiturgyCitation` + `inferChronologyTier`
 * helpers.
 */
export function resolveSourceTierBucket(
  sefariaRef: string | undefined,
  displayHe: string | undefined,
  explicitCategory?: string,
): ChronologyTier {
  return resolveCitationChronologyTier({
    ...(explicitCategory !== undefined ? { category: explicitCategory } : {}),
    ...(sefariaRef !== undefined ? { sefaria_ref: sefariaRef } : {}),
    ...(displayHe !== undefined ? { display_ref_he: displayHe } : {}),
  });
}

export function buildTopicsSortOptions(
  dict: Pick<UiStrings, "topicsSortDefault" | "topicsSortCount" | "topicsSortAlpha" | "topicsSortChrono">,
  includeChrono = false,
): readonly { readonly id: TopicsSortMode; readonly label: string }[] {
  return [
    { id: "default", label: dict.topicsSortDefault },
    { id: "count", label: dict.topicsSortCount },
    { id: "alpha", label: dict.topicsSortAlpha },
    ...(includeChrono ? [{ id: "chrono" as const, label: dict.topicsSortChrono }] : []),
  ];
}

export function formatSourceTierLabel(tier: ChronologyTier, uiLang: UiLang): string {
  const meta = CHRONOLOGY_TIER_LABELS[tier];
  return uiLang === "en" ? meta.labelEn : meta.labelHe;
}

export const CHRONOLOGY_TIER_ORDER: readonly ChronologyTier[] = [1, 2, 3, 4, 5, 6, 7];

export type MashalFamilyId = "nature_light" | "royal_society" | "craft_body" | "general";

export const MASHAL_FAMILY_ORDER: readonly MashalFamilyId[] = [
  "nature_light",
  "royal_society",
  "craft_body",
  "general",
];

const MASHAL_KEY_TO_FAMILY: Readonly<Record<string, MashalFamilyId>> = {
  light_vessel: "nature_light",
  heavenly_luminaries: "nature_light",
  king_son: "royal_society",
  merchant_treasure: "royal_society",
  battle_guard: "royal_society",
  artisan_smith: "craft_body",
  garment_vessel: "craft_body",
  body_soul: "craft_body",
  general_mashal: "general",
};

export function classifyMashalFamily(motifKey: string | undefined): MashalFamilyId {
  if (motifKey !== undefined && motifKey in MASHAL_KEY_TO_FAMILY) {
    return MASHAL_KEY_TO_FAMILY[motifKey] ?? "general";
  }
  return "general";
}

export function inferEraBandId(yearNum: number | undefined, yearHe?: string): HistoricalEraId {
  if (yearNum !== undefined && yearNum >= 5000) {
    return inferHistoricalEra(yearNum);
  }
  const h = yearHe ?? "";
  if (h.includes("תרע\"ה") || h.includes("תרע\"ו") || h.includes("תרע\"ז") || h.includes("תרע\"ח") || h.includes("עזר\"ת")) {
    return "wwi_refugee_lodz";
  }
  if (h.includes("תרע\"ט") || h.includes("עטר\"ת") || h.includes("תר\"פ") || h.includes("תרפ")) {
    return "post_wwi_poland_otwock";
  }
  return "pre_wwi_sochatchov";
}

export function extractBookPrefix(refStr: string | undefined): string {
  const s = (refStr ?? "").trim();
  if (s === "") return "Other";
  const commaIdx = s.indexOf(",");
  const head = commaIdx > 0 ? s.slice(0, commaIdx).trim() : s;
  const m = /^([A-Za-z][A-Za-z' -]*?)(?:\s+\d|$)/.exec(head);
  if (m?.[1] !== undefined && m[1].trim() !== "") return m[1].trim();
  return head.split(/\s+/)[0] ?? "Other";
}

export function extractHebrewInitial(termHe: string): string {
  const clean = stripNikudStr(termHe)
    .replace(/^["'״׳(]+/, "")
    .trim();
  if (clean === "") return "#";
  const first = clean.charAt(0);
  if (first >= "א" && first <= "ת") return first;
  return "#";
}

export function classifyFrequencyBucket(count: number): "high" | "medium" | "single" {
  if (count >= 4) return "high";
  if (count >= 2) return "medium";
  return "single";
}

export function classifyPrimerFrequencyBucket(count: number): "high" | "medium" | "low" {
  if (count >= 15) return "high";
  if (count >= 5) return "medium";
  return "low";
}

export function classifyIdfRarityBucket(score: number | undefined): "ultra" | "high" | "moderate" {
  const s = score ?? 0;
  if (s >= 7) return "ultra";
  if (s >= 6) return "high";
  return "moderate";
}

export function dominantValue(values: readonly string[], fallback = "other"): string {
  const counts = new Map<string, number>();
  for (const v of values) {
    if (v === "") continue;
    counts.set(v, (counts.get(v) ?? 0) + 1);
  }
  let bestKey = fallback;
  let bestCount = 0;
  for (const [k, c] of counts.entries()) {
    if (c > bestCount || (c === bestCount && k < bestKey)) {
      bestKey = k;
      bestCount = c;
    }
  }
  return bestKey;
}

export function sortItemsByMode<T>(
  items: readonly T[],
  mode: TopicsSortMode,
  accessors: {
    readonly getCount?: (item: T) => number;
    readonly getLabel?: (item: T) => string;
    readonly getYear?: (item: T) => number;
  },
): readonly T[] {
  if (mode === "default") return items;
  const copy = [...items];
  if (mode === "count" && accessors.getCount !== undefined) {
    const fn = accessors.getCount;
    copy.sort((a, b) => fn(b) - fn(a));
  } else if (mode === "alpha" && accessors.getLabel !== undefined) {
    const fn = accessors.getLabel;
    copy.sort((a, b) => fn(a).localeCompare(fn(b), "he"));
  } else if (mode === "chrono" && accessors.getYear !== undefined) {
    const fn = accessors.getYear;
    copy.sort((a, b) => fn(a) - fn(b));
  }
  return copy;
}

export const AVODAH_SUB_FACET_ORDER: readonly string[] = [
  "avodah_middot_nefesh",
  "avodah_torah_mitzvot",
  "avodah_galus_geulah",
  "avodah_emunah_bitachon",
  "avodah_teshuvah_tikkun",
  "avodah_general",
];

export const PRIMER_DIFFICULTY_ORDER: readonly ("intro" | "intermediate" | "deep")[] = [
  "intro",
  "intermediate",
  "deep",
];

export const HALACHA_WORK_FAMILY_ORDER: readonly string[] = [
  "avnei_nezer",
  "rambam",
  "halacha_codes",
  "talmud_mishnah",
  "rishonim_commentary",
  "tanach_midrash",
  "other_halacha",
];
