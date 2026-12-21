/**
 * Dedicated `useSyncExternalStore` store for global `EntitySnippetPopup`
 * (source / maamar snippet popup) and `DynastyMasterPopup` (Rebbe / author bio card).
 * Isolating popup open/close state here prevents re-renders in `SeferReader`,
 * `SegmentCard`, `TopicsView`, and `SourcesView`.
 */

import { useSyncExternalStore } from "react";
import type { AuthorWorkPopupTarget } from "../lib/authorWorkLookup.ts";
import type { CompassQuadrant, GraphEdgeKind, GraphNodeKind } from "../lib/graphQuery.ts";

export interface EntityExpounderContext {
  readonly maamarId: string;
  readonly citationId?: string | undefined;
  readonly expounderRef: string;
}

export interface EntitySnippetItem {
  readonly id: string;
  readonly labelHe: string;
  readonly subLabelHe?: string | undefined;
  readonly authorNameHe?: string | undefined;
  readonly edgeKind: "verified" | "inferred";
  readonly badgeLabel?: string | undefined;
  readonly quadrant?: CompassQuadrant | undefined;
  readonly nodeKind?: GraphNodeKind | undefined;
  readonly edgeKindName?: GraphEdgeKind | undefined;
  readonly internalHref?: string | undefined;
  readonly externalUrl?: string | undefined;
  readonly topicPageHref?: string | undefined;
  readonly sefariaRef?: string | undefined;
  readonly provider?: string | undefined;
  readonly isUnavailable?: boolean | undefined;
  readonly fragmentHe?: string | undefined;
  readonly biurNoteHe?: string | undefined;
  readonly quoteSpans?: readonly (readonly [number, number])[] | undefined;
  readonly matchedCitationId?: string | undefined;
  readonly matchedParallelId?: string | undefined;
  readonly matchedSelfRefId?: string | undefined;
  readonly targetMaamarId?: string | undefined;
  readonly targetSegIndex?: number | null | undefined;
  readonly expounderContext?: EntityExpounderContext | undefined;
}

export type EntityPopupSlotKind = "entity" | "dynasty" | "authorWork";

export interface EntityPopupState {
  readonly entitySnippet: {
    readonly item: EntitySnippetItem;
    readonly anchorEl: HTMLElement | null;
  } | null;
  readonly dynastyMaster: {
    readonly masterId: string;
    readonly anchorEl: HTMLElement | null;
  } | null;
  readonly authorWork: {
    readonly target: AuthorWorkPopupTarget;
    readonly anchorEl: HTMLElement | null;
  } | null;
  readonly order: readonly EntityPopupSlotKind[];
}

const DEFAULT_STATE: EntityPopupState = {
  entitySnippet: null,
  dynastyMaster: null,
  authorWork: null,
  order: [],
};

let state: EntityPopupState = DEFAULT_STATE;
const listeners = new Set<() => void>();

function emit(): void {
  for (const fn of listeners) fn();
}

export function subscribeEntityPopupStore(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function getEntityPopupSnapshot(): EntityPopupState {
  return state;
}

export function useEntityPopupSelector<T>(selector: (s: EntityPopupState) => T): T {
  return useSyncExternalStore(
    subscribeEntityPopupStore,
    () => selector(state),
    () => selector(state),
  );
}

export function openEntitySnippetPopup(
  item: EntitySnippetItem,
  anchorEl: HTMLElement | null,
): void {
  // Toggle closed if re-clicking the exact same chip
  if (state.entitySnippet !== null && state.entitySnippet.item.id === item.id) {
    closeEntitySnippetPopup();
    return;
  }
  const nextOrder: EntityPopupSlotKind[] = state.order.filter((k) => k !== "entity");
  nextOrder.push("entity");
  state = {
    ...state,
    entitySnippet: { item, anchorEl },
    order: nextOrder,
  };
  emit();
}

export function closeEntitySnippetPopup(): void {
  if (state.entitySnippet === null) return;
  state = {
    ...state,
    entitySnippet: null,
    order: state.order.filter((k) => k !== "entity"),
  };
  emit();
}

export function openDynastyMasterPopup(
  masterId: string,
  anchorEl: HTMLElement | null,
): void {
  if (masterId.trim() === "") return;
  if (state.dynastyMaster !== null && state.dynastyMaster.masterId === masterId) {
    closeDynastyMasterPopup();
    return;
  }
  const nextOrder: EntityPopupSlotKind[] = state.order.filter((k) => k !== "dynasty");
  nextOrder.push("dynasty");
  state = {
    ...state,
    dynastyMaster: { masterId, anchorEl },
    order: nextOrder,
  };
  emit();
}

export function closeDynastyMasterPopup(): void {
  if (state.dynastyMaster === null) return;
  state = {
    ...state,
    dynastyMaster: null,
    order: state.order.filter((k) => k !== "dynasty"),
  };
  emit();
}

export function openAuthorWorkPopup(
  target: AuthorWorkPopupTarget,
  anchorEl: HTMLElement | null,
): void {
  if (target.labelHe.trim() === "") return;
  if (state.authorWork !== null && state.authorWork.target.id === target.id) {
    closeAuthorWorkPopup();
    return;
  }
  const nextOrder: EntityPopupSlotKind[] = state.order.filter((k) => k !== "authorWork");
  nextOrder.push("authorWork");
  state = {
    ...state,
    authorWork: { target, anchorEl },
    order: nextOrder,
  };
  emit();
}

export function closeAuthorWorkPopup(): void {
  if (state.authorWork === null) return;
  state = {
    ...state,
    authorWork: null,
    order: state.order.filter((k) => k !== "authorWork"),
  };
  emit();
}

export function closeAllEntityPopups(): void {
  if (
    state.entitySnippet === null &&
    state.dynastyMaster === null &&
    state.authorWork === null
  ) {
    return;
  }
  state = DEFAULT_STATE;
  emit();
}
