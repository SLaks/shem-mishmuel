/**
 * Pure TypeScript external store for Intra-Paragraph Phrase-Level Argument Blueprint UI:
 *   - Active & hovered sub-move (`p2-m1`, `p2-m2`) selection,
 *   - Echo/resolution partner highlight (`resolves_step_id` <-> `step_id`),
 *   - Spine Skim (`ראשי פרקים בפנים`) dimming toggle so readers can skim only the keystone
 *     argument spine across all paragraphs without losing full context,
 *   - Zero React re-render thrash on `<SegmentMakor>` via `useSyncExternalStore`.
 */

import { createExternalStore } from "../state/createExternalStore.ts";

export interface BlueprintUiSnapshot {
  readonly activeStepId: string | null;
  readonly hoveredStepId: string | null;
  readonly spineSkimActive: boolean;
}

const DEFAULT_BLUEPRINT_UI_SNAPSHOT: BlueprintUiSnapshot = {
  activeStepId: null,
  hoveredStepId: null,
  spineSkimActive: false,
};

const blueprintStore = createExternalStore<BlueprintUiSnapshot>(
  DEFAULT_BLUEPRINT_UI_SNAPSHOT,
);

export const getBlueprintUiSnapshot = blueprintStore.getSnapshot;
export const subscribeBlueprintUi = blueprintStore.subscribe;
export const useBlueprintUiState = blueprintStore.useSnapshot;

export function setActiveBlueprintStep(stepId: string | null): void {
  blueprintStore.patchSnapshot({ activeStepId: stepId });
}

export function setHoveredBlueprintStep(stepId: string | null): void {
  blueprintStore.patchSnapshot({ hoveredStepId: stepId });
}

export function toggleBlueprintSpineSkim(force?: boolean): void {
  const cur = blueprintStore.getSnapshot();
  blueprintStore.patchSnapshot({ spineSkimActive: force ?? !cur.spineSkimActive });
}

export function resetBlueprintUiState(): void {
  const cur = blueprintStore.getSnapshot();
  if (
    cur.activeStepId === null &&
    cur.hoveredStepId === null &&
    !cur.spineSkimActive
  ) {
    return;
  }
  blueprintStore.setSnapshot(DEFAULT_BLUEPRINT_UI_SNAPSHOT);
}

/**
 * Parse a `#p<seg>-m<move>` sub-paragraph deep-link hash (e.g. `#p2-m2`) into
 * `{ stepId, segIndex, moveIndex }`, returning `null` for non-matching hashes.
 */
export function parseBlueprintDeepLinkHash(
  rawHash: string | null | undefined,
): {
  readonly stepId: string;
  readonly segIndex: number;
  readonly moveIndex: number;
} | null {
  if (typeof rawHash !== "string" || rawHash === "") return null;
  const trimmed = rawHash.startsWith("#") ? rawHash.slice(1) : rawHash;
  const m = /^p([1-9]\d*)-m([1-9]\d*)$/.exec(trimmed);
  if (!m) return null;
  const segIndex = Number(m[1]);
  const moveIndex = Number(m[2]);
  if (!Number.isSafeInteger(segIndex) || !Number.isSafeInteger(moveIndex)) {
    return null;
  }
  return {
    stepId: `p${String(segIndex)}-m${String(moveIndex)}`,
    segIndex,
    moveIndex,
  };
}
