/**
 * Pure, framework-free helpers for CitationSlip (In Sefer snippet extraction).
 */

import type { Maamar } from "../types/corpus.ts";
import { buildRawToPointedMap } from "./makorSegments.ts";

export interface InSeferSnippetOptions {
  readonly segIndex: number;
  readonly refId?: string;
  readonly sefariaRef?: string;
  readonly fallbackAnchorText?: string;
  readonly showNikud: boolean;
  readonly windowRadius?: number;
}

export interface InSeferSnippetResult {
  readonly before: string;
  readonly match: string;
  readonly after: string;
  readonly hasEllipsisStart: boolean;
  readonly hasEllipsisEnd: boolean;
  readonly stepHe: string;
  readonly segIndex: number;
}

function snapLeftToWordBoundary(text: string, idx: number, limit: number): number {
  if (idx <= 0) return 0;
  let pos = idx;
  while (pos < limit && pos < text.length && !/\s/.test(text[pos] ?? "")) {
    pos++;
  }
  while (pos < limit && pos < text.length && /\s/.test(text[pos] ?? "")) {
    pos++;
  }
  return pos;
}

function snapRightToWordBoundary(text: string, idx: number, limit: number): number {
  if (idx >= text.length) return text.length;
  let pos = idx;
  while (pos > limit && pos > 0 && !/\s/.test(text[pos - 1] ?? "")) {
    pos--;
  }
  while (pos > limit && pos > 0 && /\s/.test(text[pos - 1] ?? "")) {
    pos--;
  }
  return pos;
}

function findAnchorRange(
  maamar: Maamar,
  raw: string,
  segIndex: number,
  refId?: string,
  sefariaRef?: string,
  fallbackAnchorText?: string,
): readonly [number, number] | null {
  const citations = maamar.citations ?? [];

  if (refId !== undefined && refId !== "") {
    const exactCit = citations.find(
      (c) => c.citation_id === refId && c.seg_index === segIndex,
    );
    if (exactCit?.source_anchor !== undefined) {
      const s = Math.max(0, Math.min(raw.length, exactCit.source_anchor.char_start));
      const e = Math.max(s, Math.min(raw.length, exactCit.source_anchor.char_end));
      if (e > s) return [s, e];
    }

    const par = (maamar.parallels ?? []).find((p) => p.parallel_id === refId);
    const dh = par?.dibur_hamatchil_he?.trim() ?? "";
    if (dh !== "") {
      const idx = raw.indexOf(dh);
      if (idx >= 0) return [idx, idx + dh.length];
    }
  }

  if (sefariaRef !== undefined && sefariaRef !== "") {
    const byRef = citations.find(
      (c) => c.seg_index === segIndex && c.sefaria_ref === sefariaRef,
    );
    if (byRef?.source_anchor !== undefined) {
      const s = Math.max(0, Math.min(raw.length, byRef.source_anchor.char_start));
      const e = Math.max(s, Math.min(raw.length, byRef.source_anchor.char_end));
      if (e > s) return [s, e];
    }
  }

  const fb = fallbackAnchorText?.trim() ?? "";
  if (fb !== "") {
    const idx = raw.indexOf(fb);
    if (idx >= 0) return [idx, idx + fb.length];
  }

  return null;
}

/**
 * Extract a word-boundary-snapped excerpt from `maamar` centered on the cited
 * anchor or fallback text inside `segIndex`, preserving nikud when requested.
 */
export function extractRelevantSnippet(
  maamar: Maamar,
  options: InSeferSnippetOptions,
): InSeferSnippetResult | null {
  const {
    segIndex,
    refId,
    sefariaRef,
    fallbackAnchorText,
    showNikud,
    windowRadius = 130,
  } = options;

  const seg = maamar.segments.find((s) => s.seg_index === segIndex);
  if (seg === undefined) {
    const summary = maamar.mavo?.summary_he.trim() ?? "";
    if (summary === "") return null;
    const clipped = summary.length > windowRadius * 2;
    const endIdx = clipped
      ? snapRightToWordBoundary(summary, windowRadius * 2, 0)
      : summary.length;
    return {
      before: summary.slice(0, endIdx).trim(),
      match: "",
      after: "",
      hasEllipsisStart: false,
      hasEllipsisEnd: endIdx < summary.length,
      stepHe: "",
      segIndex,
    };
  }

  const raw = seg.source_raw;
  if (raw === "") return null;
  const display = showNikud && seg.source_nikud ? seg.source_nikud : raw;
  const rawToPointed = buildRawToPointedMap(raw, display);

  const range = findAnchorRange(maamar, raw, segIndex, refId, sefariaRef, fallbackAnchorText);
  if (range !== null) {
    const [aStart, aEnd] = range;
    const winStartRaw = Math.max(0, aStart - windowRadius);
    const winStart =
      winStartRaw > 0 ? snapLeftToWordBoundary(raw, winStartRaw, aStart) : 0;
    const winEndRaw = Math.min(raw.length, aEnd + windowRadius);
    const winEnd =
      winEndRaw < raw.length ? snapRightToWordBoundary(raw, winEndRaw, aEnd) : raw.length;

    const pWinStart = rawToPointed[winStart] ?? 0;
    const pAStart = rawToPointed[aStart] ?? pWinStart;
    const pAEnd = rawToPointed[aEnd] ?? pAStart;
    const pWinEnd = rawToPointed[winEnd] ?? display.length;

    return {
      before: display.slice(pWinStart, pAStart),
      match: display.slice(pAStart, pAEnd),
      after: display.slice(pAEnd, pWinEnd),
      hasEllipsisStart: winStart > 0,
      hasEllipsisEnd: winEnd < raw.length,
      stepHe: seg.step_he ?? "",
      segIndex,
    };
  }

  const maxLen = windowRadius * 2;
  const winEnd =
    raw.length > maxLen ? snapRightToWordBoundary(raw, maxLen, 0) : raw.length;
  const pWinEnd = rawToPointed[winEnd] ?? display.length;
  return {
    before: display.slice(0, pWinEnd).trim(),
    match: "",
    after: "",
    hasEllipsisStart: false,
    hasEllipsisEnd: winEnd < raw.length,
    stepHe: seg.step_he ?? "",
    segIndex,
  };
}

export interface SlipScrollInput {
  readonly slipTop: number;
  readonly slipBottom: number;
  readonly spanTop: number;
  readonly topBarBottom: number;
  readonly viewportHeight: number;
  readonly topMargin?: number;
  readonly bottomMargin?: number;
}

/**
 * Compute the positive vertical scroll delta (in pixels) needed to bring an
 * open citation slip extending below the viewport fully into view while
 * keeping the entire highlighted source span visible below the sticky top bar.
 */
export function computeSlipScrollDelta(input: SlipScrollInput): number {
  const {
    slipTop,
    slipBottom,
    spanTop,
    topBarBottom,
    viewportHeight,
    topMargin = 12,
    bottomMargin = 16,
  } = input;

  if (
    !Number.isFinite(slipTop) ||
    !Number.isFinite(slipBottom) ||
    !Number.isFinite(spanTop) ||
    !Number.isFinite(topBarBottom) ||
    !Number.isFinite(viewportHeight) ||
    viewportHeight <= 0
  ) {
    return 0;
  }

  const safeTop = Math.max(0, topBarBottom) + topMargin;
  const safeBottom = viewportHeight - bottomMargin;
  if (slipBottom <= safeBottom) return 0;

  const needScrollDown = slipBottom - safeBottom;
  const groupTop = Math.min(slipTop, spanTop);
  const maxScrollDown = Math.max(0, groupTop - safeTop);
  const delta = Math.min(needScrollDown, maxScrollDown);
  return delta > 1 ? Math.round(delta) : 0;
}

export interface SlipSize {
  readonly width: number;
  readonly height: number | null;
}

export interface SlipCardHeightStyle {
  readonly height?: string;
  readonly maxHeight: string;
}

/**
 * Compute inline height CSS constraints for the active desktop Citation Slip card.
 * When `fitToContent` is true (on opening a new popup), only `maxHeight` is set so
 * shorter content shrinks to fit without discarding the stored taller height.
 */
export function resolveSlipCardHeightStyle(
  customHeight: number | null | undefined,
  fitToContent: boolean,
): SlipCardHeightStyle | undefined {
  if (customHeight === null || customHeight === undefined || !Number.isFinite(customHeight)) {
    return undefined;
  }
  const maxHeight = `min(${String(Math.round(customHeight))}px, calc(100vh - 76px))`;
  if (fitToContent) {
    return { maxHeight };
  }
  return { height: maxHeight, maxHeight };
}

export interface SlipSizeBounds {
  readonly minWidth?: number;
  readonly maxWidth: number;
  readonly minHeight?: number;
  readonly maxHeight: number;
}

/**
 * Clamp a user-resized Citation Slip size to safe desktop viewport bounds.
 */
export function clampSlipSize(size: SlipSize, bounds: SlipSizeBounds): SlipSize {
  const minW = Math.max(200, bounds.minWidth ?? 320);
  const maxW = Math.max(minW, Math.round(bounds.maxWidth));
  const width = Number.isFinite(size.width)
    ? Math.round(Math.max(minW, Math.min(maxW, size.width)))
    : Math.min(544, maxW);

  if (size.height === null || !Number.isFinite(size.height)) {
    return { width, height: null };
  }
  const minH = Math.max(160, bounds.minHeight ?? 200);
  const maxH = Math.max(minH, Math.round(bounds.maxHeight));
  const height = Math.round(Math.max(minH, Math.min(maxH, size.height)));
  return { width, height };
}

/**
 * Project a citation anchor's raw character slice into `seg.source_nikud` when
 * `showNikud` is enabled, falling back cleanly to `fallbackText`.
 */
export function extractPointedAnchorText(
  maamar: Maamar | null,
  segIndex: number,
  charStart: number | undefined,
  charEnd: number | undefined,
  fallbackText: string,
  showNikud: boolean,
): string {
  if (!showNikud || maamar === null || charStart === undefined || charEnd === undefined) {
    return fallbackText;
  }
  const seg = maamar.segments.find((s) => s.seg_index === segIndex);
  const pointed = seg?.source_nikud;
  if (seg === undefined || pointed === undefined || pointed === "") {
    return fallbackText;
  }
  const raw = seg.source_raw;
  const s = Math.max(0, Math.min(raw.length, charStart));
  const e = Math.max(s, Math.min(raw.length, charEnd));
  if (e <= s) return fallbackText;
  const rawToPointed = buildRawToPointedMap(raw, pointed);
  const pStart = rawToPointed[s] ?? 0;
  const pEnd = rawToPointed[e] ?? pointed.length;
  const slice = pointed.slice(pStart, pEnd).trim();
  return slice !== "" ? slice : fallbackText;
}

export interface OpenSlipTargetRef {
  readonly kind: "cit" | "par" | "sr";
  readonly id: string;
}

/**
 * Return true when a clicked citation, parallel, or self-ref matches the
 * currently open active slip card so clicking it again pulses the popup.
 */
export function shouldPulseOpenSlip(
  open: OpenSlipTargetRef | null,
  clicked: OpenSlipTargetRef | null,
): boolean {
  if (open === null || clicked === null) return false;
  if (open.id === "" || clicked.id === "") return false;
  return open.kind === clicked.kind && open.id === clicked.id;
}

export interface SlipPulseDispatcher {
  readonly register: (fn: ((target: OpenSlipTargetRef) => boolean) | null) => void;
  readonly triggerIfOpen: (target: OpenSlipTargetRef) => boolean;
}

/**
 * Pure, DOM-free callback dispatcher bridging click events in the reader to
 * the currently mounted active CitationSlip pulse animation.
 */
export function createSlipPulseDispatcher(): SlipPulseDispatcher {
  let handler: ((target: OpenSlipTargetRef) => boolean) | null = null;
  return {
    register: (fn) => {
      handler = fn;
    },
    triggerIfOpen: (target) => (handler !== null ? handler(target) : false),
  };
}
