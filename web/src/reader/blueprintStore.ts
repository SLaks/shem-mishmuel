/**
 * Pure TypeScript external store for Intra-Paragraph Phrase-Level Argument Blueprint UI:
 *   - Active & hovered sub-move (`p2-m1`, `p2-m2`) selection,
 *   - Echo/resolution partner highlight (`resolves_step_id` <-> `step_id`),
 *   - Spine Skim (`ראשי פרקים בפנים`) dimming toggle so readers can skim only the keystone
 *     argument spine across all paragraphs without losing full context,
 *   - Zero React re-render thrash on `<SegmentMakor>` via `useSyncExternalStore`.
 */

import { useSyncExternalStore } from "react";

export interface BlueprintUiSnapshot {
  readonly activeStepId: string | null;
  readonly hoveredStepId: string | null;
  readonly spineSkimActive: boolean;
}

let state: BlueprintUiSnapshot = {
  activeStepId: null,
  hoveredStepId: null,
  spineSkimActive: false,
};

const listeners = new Set<() => void>();

function emitChange(): void {
  for (const fn of listeners) {
    fn();
  }
}

export function getBlueprintUiSnapshot(): BlueprintUiSnapshot {
  return state;
}

export function subscribeBlueprintUi(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useBlueprintUiState(): BlueprintUiSnapshot {
  return useSyncExternalStore(
    subscribeBlueprintUi,
    getBlueprintUiSnapshot,
    getBlueprintUiSnapshot,
  );
}

export function setActiveBlueprintStep(stepId: string | null): void {
  if (state.activeStepId === stepId) return;
  state = { ...state, activeStepId: stepId };
  emitChange();
}

export function setHoveredBlueprintStep(stepId: string | null): void {
  if (state.hoveredStepId === stepId) return;
  state = { ...state, hoveredStepId: stepId };
  emitChange();
}

export function toggleBlueprintSpineSkim(force?: boolean): void {
  const next = force ?? !state.spineSkimActive;
  if (state.spineSkimActive === next) return;
  state = { ...state, spineSkimActive: next };
  emitChange();
}

export function resetBlueprintUiState(): void {
  if (
    state.activeStepId === null &&
    state.hoveredStepId === null &&
    !state.spineSkimActive
  ) {
    return;
  }
  state = {
    activeStepId: null,
    hoveredStepId: null,
    spineSkimActive: false,
  };
  emitChange();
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
