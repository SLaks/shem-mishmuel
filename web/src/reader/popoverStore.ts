/**
 * Dedicated `useSyncExternalStore` store for reader inline annotation popovers
 * (`#rt-popover`), hover previews (`#preview-popover`), and selection toolbar
 * (`#selection-toolbar`). Isolating hover/selection UI here guarantees zero
 * React re-renders in `SeferReader`, `SegmentCard`, or `SegmentMakor`.
 */

import { useSyncExternalStore } from "react";
import { cssEscapeId } from "../utils/format.ts";
import type { SealStatus } from "../components/common/Icons.tsx";
import { createSlipPulseDispatcher, type OpenSlipTargetRef } from "./slipHelpers.ts";

export interface InlinePopoverMeta {
  readonly segIndex: number | null;
  readonly anchorText: string;
  readonly rtId: string | null;
  readonly rtText: string;
  readonly glossId: string | null;
  readonly glossPhrase: string;
  readonly glossText: string;
  readonly typoId: string | null;
  readonly typoOrig: string;
  readonly typoSugg: string;
  readonly typoNote: string;
}

export interface InlineAnnotationTarget extends InlinePopoverMeta {
  readonly anchorEl: HTMLElement;
  readonly key: string;
}

export interface RtPopoverSnapshot {
  readonly visible: boolean;
  readonly pinned: boolean;
  readonly left: number;
  readonly top: number;
  readonly simpleRtOnly: boolean;
  readonly meta: InlinePopoverMeta | null;
}

export interface PreviewPopoverSnapshot {
  readonly visible: boolean;
  readonly title: string;
  readonly left: number;
  readonly top: number;
  readonly kind: "citation" | "selfref";
  readonly sealStatus: SealStatus;
  readonly unavailableText: string | null;
  readonly rawExcerpt: string;
  readonly quoteSpans: unknown;
  readonly diyukSpan: unknown;
  readonly snippetText: string;
}

export interface SelectionToolbarSnapshot {
  readonly visible: boolean;
  readonly left: number;
  readonly top: number;
  readonly segIndex: number | null;
  readonly selectedText: string;
}

interface PopoverStoreState {
  readonly rt: RtPopoverSnapshot;
  readonly preview: PreviewPopoverSnapshot;
  readonly selectionToolbar: SelectionToolbarSnapshot;
}

const DEFAULT_RT: RtPopoverSnapshot = {
  visible: false,
  pinned: false,
  left: -9999,
  top: -9999,
  simpleRtOnly: false,
  meta: null,
};

const DEFAULT_PREVIEW: PreviewPopoverSnapshot = {
  visible: false,
  title: "",
  left: 0,
  top: 0,
  kind: "citation",
  sealStatus: "blind",
  unavailableText: null,
  rawExcerpt: "",
  quoteSpans: null,
  diyukSpan: null,
  snippetText: "",
};

const DEFAULT_SEL_TOOLBAR: SelectionToolbarSnapshot = {
  visible: false,
  left: 0,
  top: 0,
  segIndex: null,
  selectedText: "",
};

let state: PopoverStoreState = {
  rt: DEFAULT_RT,
  preview: DEFAULT_PREVIEW,
  selectionToolbar: DEFAULT_SEL_TOOLBAR,
};

let activeTriggerEl: HTMLElement | null = null;
let activePopoverKey: string | null = null;
let activeScrollY: number | null = null;
let selectionToolbarScrollY: number | null = null;
let activeRtId: string | null = null;
let activeGlossId: string | null = null;
let activeTypoId: string | null = null;
let glossPulseId: string | null = null;
let glossPulseTimer: ReturnType<typeof setTimeout> | null = null;
let slipAnchorEl: HTMLElement | null = null;
let slipOverlapCitIds: readonly string[] = [];
let slipPopHandler: (() => boolean) | null = null;
const transientPopupStack: { readonly id: string; readonly pop: () => boolean }[] = [];
const slipPulseDispatcher = createSlipPulseDispatcher();

export function registerSlipPopHandler(fn: (() => boolean) | null): void {
  slipPopHandler = fn;
}

export function popNestedSlipIfAny(): boolean {
  return slipPopHandler !== null ? slipPopHandler() : false;
}

export function pushTransientPopupPopHandler(id: string, pop: () => boolean): void {
  const existingIdx = transientPopupStack.findIndex((e) => e.id === id);
  if (existingIdx >= 0) {
    transientPopupStack.splice(existingIdx, 1);
  }
  transientPopupStack.push({ id, pop });
}

export function unregisterTransientPopupPopHandler(id: string): void {
  const idx = transientPopupStack.findIndex((e) => e.id === id);
  if (idx >= 0) {
    transientPopupStack.splice(idx, 1);
  }
}

export function popTransientPopupIfAny(): boolean {
  while (transientPopupStack.length > 0) {
    const top = transientPopupStack.pop();
    if (top?.pop() === true) {
      return true;
    }
  }
  return false;
}

export function registerSlipPulseHandler(
  fn: ((target: OpenSlipTargetRef) => boolean) | null,
): void {
  slipPulseDispatcher.register(fn);
}

export function triggerSlipPulseIfOpen(target: OpenSlipTargetRef): boolean {
  return slipPulseDispatcher.triggerIfOpen(target);
}

export function setSlipAnchorEl(el: HTMLElement | null): void {
  slipAnchorEl = el;
}

export function getSlipAnchorEl(): HTMLElement | null {
  return slipAnchorEl;
}

export function setSlipOverlapCitIds(ids: readonly string[]): void {
  slipOverlapCitIds = ids;
}

export function getSlipOverlapCitIds(): readonly string[] {
  return slipOverlapCitIds;
}

export function getLastLineAnchorRect(el: Element): DOMRect {
  const rects = Array.from(el.getClientRects()).filter(
    (r) => r.width > 0 || r.height > 0,
  );
  if (rects.length === 0) return el.getBoundingClientRect();
  return rects[rects.length - 1] ?? el.getBoundingClientRect();
}

const listeners = new Set<() => void>();

function emit(): void {
  for (const fn of listeners) fn();
}

export function subscribePopoverStore(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function usePopoverSelector<T>(selector: (s: PopoverStoreState) => T): T {
  return useSyncExternalStore(
    subscribePopoverStore,
    () => selector(state),
    () => selector(state),
  );
}

export function getInlineAnnotationTarget(
  el: Element | null,
): InlineAnnotationTarget | null {
  if (el === null || typeof el.closest !== "function") return null;
  const typoEl = el.closest<HTMLElement>(".text-typo");
  const rtEl = el.closest<HTMLElement>(".rt-abbr");
  const glossEl = el.closest<HTMLElement>(".term-gloss");
  const anchorEl = typoEl ?? rtEl ?? glossEl;
  if (anchorEl === null) return null;

  const typoId = typoEl?.dataset["typoId"] ?? null;
  const typoOrig = typoEl?.dataset["typoOrig"] ?? "";
  const typoSugg = typoEl?.dataset["typoSugg"] ?? "";
  const typoNote = typoEl?.dataset["typoNote"] ?? "";
  const rtId = rtEl?.dataset["rtId"] ?? null;
  const rtText = rtEl?.dataset["expanded"] ?? "";
  const glossId = glossEl?.dataset["glossId"] ?? null;
  const glossPhrase = glossEl?.dataset["glossPhrase"] ?? "";
  const glossText = glossEl?.dataset["gloss"] ?? "";
  if (typoSugg === "" && rtText === "" && glossText === "") return null;

  const segEl = el.closest<HTMLElement>(".segment-block[data-seg]");
  const parsedSeg = segEl ? Number(segEl.dataset["seg"]) : NaN;
  const segIndex = Number.isFinite(parsedSeg) && parsedSeg > 0 ? parsedSeg : null;

  return {
    anchorEl,
    segIndex,
    anchorText: anchorEl.textContent.trim(),
    typoId,
    typoOrig,
    typoSugg,
    typoNote,
    rtId,
    rtText,
    glossId,
    glossPhrase,
    glossText,
    key: `${typoId ?? ""}|${rtId ?? ""}|${glossId ?? ""}`,
  };
}

export function getAnchorRect(
  el: Element,
  point: { readonly x: number; readonly y: number } | null = null,
): DOMRect {
  const rects = Array.from(el.getClientRects()).filter(
    (r) => r.width > 0 || r.height > 0,
  );
  if (rects.length === 0) return el.getBoundingClientRect();

  if (point !== null && Number.isFinite(point.x) && Number.isFinite(point.y)) {
    const hit = rects.find(
      (r) =>
        point.x >= r.left - 2 &&
        point.x <= r.right + 2 &&
        point.y >= r.top - 4 &&
        point.y <= r.bottom + 4,
    );
    if (hit !== undefined) return hit;

    let best = rects[0];
    if (best === undefined) return el.getBoundingClientRect();
    let bestDist = Infinity;
    for (const r of rects) {
      const dy =
        point.y < r.top ? r.top - point.y : point.y > r.bottom ? point.y - r.bottom : 0;
      const dx =
        point.x < r.left ? r.left - point.x : point.x > r.right ? point.x - r.right : 0;
      const dist = dy * 1000 + dx;
      if (dist < bestDist) {
        bestDist = dist;
        best = r;
      }
    }
    return best;
  }

  return rects[0] ?? el.getBoundingClientRect();
}

export function setGroupHighlight(
  rtId: string | null,
  glossId: string | null,
  typoId: string | null,
  opts: { readonly active: boolean; readonly hover: boolean },
): void {
  const sheet = document.getElementById("sefer-sheet");
  if (sheet === null) return;
  if (typoId !== null && typoId !== "") {
    sheet
      .querySelectorAll(`.text-typo[data-typo-id="${cssEscapeId(typoId)}"]`)
      .forEach((node) => {
        node.classList.toggle("typo-active", opts.active);
        node.classList.toggle("typo-hover", opts.hover);
      });
  }
  if (rtId !== null && rtId !== "") {
    sheet
      .querySelectorAll(`.rt-abbr[data-rt-id="${cssEscapeId(rtId)}"]`)
      .forEach((node) => {
        node.classList.toggle("rt-active", opts.active);
        node.classList.toggle("rt-hover", opts.hover);
      });
  }
  if (glossId !== null && glossId !== "") {
    sheet
      .querySelectorAll(`[data-gloss-id="${cssEscapeId(glossId)}"]`)
      .forEach((node) => {
        node.classList.toggle("gloss-active", opts.active);
        node.classList.toggle("gloss-hover", opts.hover);
      });
  }
}

export function isRtPopoverPinned(): boolean {
  return state.rt.visible && state.rt.pinned;
}

export function getActivePopoverScrollY(): number | null {
  return activeScrollY;
}

export function getSelectionToolbarScrollY(): number | null {
  return selectionToolbarScrollY;
}

export function getActivePopoverMeta(): InlinePopoverMeta | null {
  return state.rt.meta;
}

export function hideRtPopover(): void {
  if (activeTriggerEl !== null) {
    activeTriggerEl.removeAttribute("aria-describedby");
  }
  if (activeRtId !== null || activeGlossId !== null || activeTypoId !== null) {
    setGroupHighlight(activeRtId, activeGlossId, activeTypoId, {
      active: false,
      hover: false,
    });
  }
  activeTriggerEl = null;
  activePopoverKey = null;
  activeScrollY = null;
  activeRtId = null;
  activeGlossId = null;
  activeTypoId = null;

  if (state.rt.visible || state.rt.meta !== null) {
    state = { ...state, rt: DEFAULT_RT };
    emit();
  }
}

export function showInlinePopover(
  el: Element | null,
  options: {
    readonly pin?: boolean;
    readonly point?: { readonly x: number; readonly y: number } | null;
  } = {},
): void {
  const pin = options.pin ?? false;
  const point = options.point ?? null;
  const target = getInlineAnnotationTarget(el);
  if (target === null) return;

  if (
    pin &&
    state.rt.pinned &&
    activePopoverKey === target.key &&
    state.rt.visible
  ) {
    hideRtPopover();
    return;
  }
  if (
    !pin &&
    !state.rt.pinned &&
    activePopoverKey === target.key &&
    activeTriggerEl === target.anchorEl &&
    state.rt.visible
  ) {
    return;
  }

  if (activeTriggerEl !== null && activeTriggerEl !== target.anchorEl) {
    activeTriggerEl.removeAttribute("aria-describedby");
  }
  if (activeRtId !== null || activeGlossId !== null || activeTypoId !== null) {
    setGroupHighlight(activeRtId, activeGlossId, activeTypoId, {
      active: false,
      hover: false,
    });
  }

  activeTriggerEl = target.anchorEl;
  activePopoverKey = target.key;
  activeScrollY = window.scrollY;
  activeRtId = target.rtId;
  activeGlossId = target.glossId;
  activeTypoId = target.typoId;

  target.anchorEl.setAttribute("aria-describedby", "rt-popover");
  setGroupHighlight(activeRtId, activeGlossId, activeTypoId, {
    active: pin,
    hover: !pin,
  });

  const hasTypo = target.typoSugg !== "";
  const hasRt = target.rtText !== "";
  const hasGloss = target.glossText !== "";
  const rowCount = (hasTypo ? 1 : 0) + (hasRt ? 1 : 0) + (hasGloss ? 1 : 0);

  const meta: InlinePopoverMeta = {
    segIndex: target.segIndex,
    anchorText: target.anchorText,
    rtId: target.rtId,
    rtText: target.rtText,
    glossId: target.glossId,
    glossPhrase: target.glossPhrase,
    glossText: target.glossText,
    typoId: target.typoId,
    typoOrig: target.typoOrig,
    typoSugg: target.typoSugg,
    typoNote: target.typoNote,
  };

  // First render offscreen, then position against the actual anchor rect
  state = {
    ...state,
    rt: {
      visible: true,
      pinned: pin,
      left: -9999,
      top: -9999,
      simpleRtOnly: rowCount === 1 && hasRt && !pin,
      meta,
    },
  };
  emit();

  requestAnimationFrame(() => {
    const pop = document.getElementById("rt-popover");
    if (pop === null || !state.rt.visible) return;
    const elRect = getAnchorRect(target.anchorEl, point);
    const popRect = pop.getBoundingClientRect();
    const pad = 12;
    const gap = 8;
    const topBarBottom =
      document.querySelector(".top-bar")?.getBoundingClientRect().bottom ?? 0;
    const topSafe = Math.max(pad, topBarBottom + 6);

    let left = elRect.left + elRect.width / 2 - popRect.width / 2;
    left = Math.max(
      pad,
      Math.min(window.innerWidth - popRect.width - pad, left),
    );

    let top = elRect.top - popRect.height - gap;
    if (top < topSafe) {
      top = Math.min(
        window.innerHeight - popRect.height - pad,
        Math.max(topSafe, elRect.bottom + gap),
      );
    }

    state = {
      ...state,
      rt: {
        ...state.rt,
        left: Math.round(left),
        top: Math.round(top),
      },
    };
    emit();
  });
}

export function pulseGlossGroup(glossId: string): void {
  const sheet = document.getElementById("sefer-sheet");
  if (sheet === null || glossId === "") return;
  if (glossPulseTimer !== null) {
    clearTimeout(glossPulseTimer);
    glossPulseTimer = null;
  }
  if (glossPulseId !== null) {
    sheet
      .querySelectorAll(`[data-gloss-id="${cssEscapeId(glossPulseId)}"]`)
      .forEach((node) => { node.classList.remove("gloss-pulse"); });
  }
  glossPulseId = glossId;
  sheet
    .querySelectorAll(`[data-gloss-id="${cssEscapeId(glossId)}"]`)
    .forEach((node) => { node.classList.add("gloss-pulse"); });

  glossPulseTimer = setTimeout(() => {
    if (glossPulseId !== null) {
      document
        .getElementById("sefer-sheet")
        ?.querySelectorAll(`[data-gloss-id="${cssEscapeId(glossPulseId)}"]`)
        .forEach((node) => { node.classList.remove("gloss-pulse"); });
    }
    glossPulseId = null;
    glossPulseTimer = null;
  }, 1400);
}

export function showPreviewPopover(next: PreviewPopoverSnapshot): void {
  state = { ...state, preview: next };
  emit();
}

export function hidePreviewPopover(): void {
  if (state.preview.visible) {
    state = { ...state, preview: DEFAULT_PREVIEW };
    emit();
  }
}

export function showSelectionToolbar(next: SelectionToolbarSnapshot): void {
  selectionToolbarScrollY = typeof window !== "undefined" ? window.scrollY : null;
  state = { ...state, selectionToolbar: next };
  emit();
}

export function hideSelectionToolbar(): void {
  selectionToolbarScrollY = null;
  if (state.selectionToolbar.visible) {
    state = { ...state, selectionToolbar: DEFAULT_SEL_TOOLBAR };
    emit();
  }
}
