import { useCallback, useMemo, useState } from "react";
import { isLiturgyCitation } from "../../lib/apparatusV2.ts";
import {
  CHRONOLOGY_TIER_LABELS,
  inferChronologyTier,
  type ChronologyTier,
} from "../../lib/graphQuery.ts";
import type { UiLang } from "../../types/corpus.ts";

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
 * Resolve a reliable Chronology Tier bucket (`T1..T7`) for any source reference
 * or display label using the canonical `isLiturgyCitation` + `inferChronologyTier`
 * helpers.
 */
export function resolveSourceTierBucket(
  sefariaRef: string | undefined,
  displayHe: string | undefined,
  explicitCategory?: string,
): ChronologyTier {
  if (
    isLiturgyCitation({
      ...(explicitCategory !== undefined ? { category: explicitCategory } : {}),
      ...(sefariaRef !== undefined ? { sefaria_ref: sefariaRef } : {}),
      ...(displayHe !== undefined ? { display_ref_he: displayHe } : {}),
    })
  ) {
    return 4;
  }
  return inferChronologyTier(explicitCategory, sefariaRef, displayHe);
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
