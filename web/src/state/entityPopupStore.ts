/**
 * Dedicated `useSyncExternalStore` store for global `EntitySnippetPopup`
 * (source / maamar snippet popup) and `DynastyMasterPopup` (Rebbe / author bio card).
 * Isolating popup open/close state here prevents re-renders in `SeferReader`,
 * `SegmentCard`, `TopicsView`, and `SourcesView`.
 */

import type { AuthorWorkPopupTarget } from "../lib/authorWorkLookup.ts";
import type { CompassQuadrant, GraphEdgeKind, GraphNodeKind } from "../lib/graphQuery.ts";
import { createExternalStore } from "./createExternalStore.ts";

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

const entityPopupStore = createExternalStore<EntityPopupState>(DEFAULT_STATE);

export const subscribeEntityPopupStore = entityPopupStore.subscribe;
export const getEntityPopupSnapshot = entityPopupStore.getSnapshot;
export const useEntityPopupSelector = entityPopupStore.useSelector;

export function openEntitySnippetPopup(
  item: EntitySnippetItem,
  anchorEl: HTMLElement | null,
): void {
  const state = entityPopupStore.getSnapshot();
  // Toggle closed if re-clicking the exact same chip
  if (state.entitySnippet !== null && state.entitySnippet.item.id === item.id) {
    closeEntitySnippetPopup();
    return;
  }
  const nextOrder: EntityPopupSlotKind[] = state.order.filter((k) => k !== "entity");
  nextOrder.push("entity");
  entityPopupStore.setSnapshot({
    ...state,
    entitySnippet: { item, anchorEl },
    order: nextOrder,
  });
}

export function closeEntitySnippetPopup(): void {
  const state = entityPopupStore.getSnapshot();
  if (state.entitySnippet === null) return;
  entityPopupStore.setSnapshot({
    ...state,
    entitySnippet: null,
    order: state.order.filter((k) => k !== "entity"),
  });
}

export function openDynastyMasterPopup(
  masterId: string,
  anchorEl: HTMLElement | null,
): void {
  if (masterId.trim() === "") return;
  const state = entityPopupStore.getSnapshot();
  if (state.dynastyMaster !== null && state.dynastyMaster.masterId === masterId) {
    closeDynastyMasterPopup();
    return;
  }
  const nextOrder: EntityPopupSlotKind[] = state.order.filter((k) => k !== "dynasty");
  nextOrder.push("dynasty");
  entityPopupStore.setSnapshot({
    ...state,
    dynastyMaster: { masterId, anchorEl },
    order: nextOrder,
  });
}

export function closeDynastyMasterPopup(): void {
  const state = entityPopupStore.getSnapshot();
  if (state.dynastyMaster === null) return;
  entityPopupStore.setSnapshot({
    ...state,
    dynastyMaster: null,
    order: state.order.filter((k) => k !== "dynasty"),
  });
}

export function openAuthorWorkPopup(
  target: AuthorWorkPopupTarget,
  anchorEl: HTMLElement | null,
): void {
  if (target.labelHe.trim() === "") return;
  const state = entityPopupStore.getSnapshot();
  if (state.authorWork !== null && state.authorWork.target.id === target.id) {
    closeAuthorWorkPopup();
    return;
  }
  const nextOrder: EntityPopupSlotKind[] = state.order.filter((k) => k !== "authorWork");
  nextOrder.push("authorWork");
  entityPopupStore.setSnapshot({
    ...state,
    authorWork: { target, anchorEl },
    order: nextOrder,
  });
}

export function closeAuthorWorkPopup(): void {
  const state = entityPopupStore.getSnapshot();
  if (state.authorWork === null) return;
  entityPopupStore.setSnapshot({
    ...state,
    authorWork: null,
    order: state.order.filter((k) => k !== "authorWork"),
  });
}

export function closeAllEntityPopups(): void {
  const state = entityPopupStore.getSnapshot();
  if (
    state.entitySnippet === null &&
    state.dynastyMaster === null &&
    state.authorWork === null
  ) {
    return;
  }
  entityPopupStore.setSnapshot(DEFAULT_STATE);
}
