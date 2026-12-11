import {
  locateSelectionInSource,
  type MistakeCategoryId,
  type MistakeLocation,
} from "../../mistake-store.js";
import type { ActiveView, Maamar } from "../types/corpus.ts";

export interface CapturedSelection {
  readonly selectedText: string;
  readonly location: Partial<MistakeLocation>;
}

export interface SelectionCaptureContext {
  readonly activeView: ActiveView;
  readonly currentMaamar: Maamar | null;
  readonly currentSegIndex: number | null;
  readonly currentSubSegIndex: number | null;
  readonly buildMaamarUrl: (
    maamarId: string,
    opts?: { readonly seg?: number | null; readonly sub?: number | null },
  ) => string;
}

let pendingSelectionCapture: {
  readonly ts: number;
  readonly data: CapturedSelection;
} | null = null;

export function detectSelectionContainer(node: Node | null): {
  readonly containerEl: Element | null;
  readonly containerType: string;
} {
  const el =
    node?.nodeType === 3 ? node.parentElement : (node as Element | null);
  if (el === null || typeof el.closest !== "function") {
    return { containerEl: null, containerType: "page" };
  }
  const checks: readonly (readonly [string, string])[] = [
    [".makor-passage", "makor"],
    [".para-margin-gloss", "margin_gloss"],
    [".mavo-box", "mavo"],
    [".iyun-card", "iyun"],
    [".heara-item", "hearot"],
    ["#drawer-body", "drawer"],
    [".segment-block[data-seg]", "segment"],
  ];
  for (const [sel, kind] of checks) {
    const match = el.closest(sel);
    if (match !== null) return { containerEl: match, containerType: kind };
  }
  return { containerEl: el, containerType: "page" };
}

export function inferCategoryFromContainerType(
  containerType: string | null | undefined,
): MistakeCategoryId {
  if (containerType === "makor") return "nikud";
  if (containerType === "margin_gloss" || containerType === "mavo") return "gloss";
  if (containerType === "iyun") return "parallel";
  if (containerType === "hearot") return "citation";
  return "nikud";
}

export function captureDomSelection(
  ctx: SelectionCaptureContext,
): CapturedSelection | null {
  if (
    typeof window === "undefined" ||
    typeof window.getSelection !== "function"
  ) {
    return null;
  }
  const sel = window.getSelection();
  if (sel === null || sel.rangeCount === 0 || sel.isCollapsed) return null;
  const rawSelStr = sel.toString().trim();
  if (rawSelStr === "") return null;

  const range = sel.getRangeAt(0);
  const rawCommon: Node | null = range.commonAncestorContainer;
  const commonEl: Element | null =
    rawCommon.nodeType === 3
      ? rawCommon.parentElement
      : (rawCommon as Element | null);
  const insideModalOrInput = commonEl?.closest("#modal-card, input, textarea, select") ?? null;
  if (commonEl === null || insideModalOrInput !== null) {
    return null;
  }

  const { containerEl, containerType } = detectSelectionContainer(commonEl);
  let charStart: number | null = null;
  let charEnd: number | null = null;
  let selectedText = rawSelStr;
  let prefix: string | null = null;
  let suffix: string | null = null;
  let occurrenceIndex: number | null = null;
  let occurrenceTotal: number | null = null;

  if (containerEl !== null) {
    const walker = document.createTreeWalker(containerEl, NodeFilter.SHOW_TEXT);
    let containerText = "";
    let rawStart: number | null = null;
    let rawEnd: number | null = null;
    let lastInsideEnd: number | null = null;
    let textNode: Node | null;

    while ((textNode = walker.nextNode()) !== null) {
      const parentEl = textNode.parentElement;
      if (
        parentEl?.closest(
          ".cit-sup, .rt-inline-exp, .typo-inline-corr, .typo-inline-sugg, [aria-hidden='true']",
        ) !== null
      ) {
        continue;
      }
      const val = textNode.nodeValue ?? "";
      const nodeStart = containerText.length;
      const nodeEnd = nodeStart + val.length;

      if (textNode === range.startContainer) {
        rawStart =
          nodeStart + Math.min(val.length, Math.max(0, range.startOffset));
      } else if (rawStart === null) {
        try {
          if (range.comparePoint(textNode, 0) >= 0) rawStart = nodeStart;
        } catch {
          // ignore range boundary errors
        }
      }

      if (textNode === range.endContainer) {
        rawEnd = nodeStart + Math.min(val.length, Math.max(0, range.endOffset));
      } else if (rawEnd === null) {
        try {
          if (range.comparePoint(textNode, val.length) <= 0) {
            lastInsideEnd = nodeEnd;
          }
        } catch {
          // ignore range boundary errors
        }
      }

      containerText += val;
    }

    if (rawEnd === null && lastInsideEnd !== null) {
      rawEnd = lastInsideEnd;
    }

    if (rawStart !== null && rawEnd !== null && rawEnd > rawStart) {
      const slice = containerText.slice(rawStart, rawEnd);
      const trimmed = slice.trim();
      if (trimmed !== "") {
        const leadWs = slice.length - slice.trimStart().length;
        const trailWs = slice.length - slice.trimEnd().length;
        charStart = rawStart + leadWs;
        charEnd = rawEnd - trailWs;
        selectedText = containerText.slice(charStart, charEnd);
        const rawPrefix = containerText
          .slice(Math.max(0, charStart - 28), charStart)
          .replace(/\s+/g, " ")
          .trim();
        const rawSuffix = containerText
          .slice(charEnd, charEnd + 28)
          .replace(/\s+/g, " ")
          .trim();
        prefix = rawPrefix !== "" ? rawPrefix : null;
        suffix = rawSuffix !== "" ? rawSuffix : null;

        let total = 0;
        let foundIdx: number | null = null;
        let searchPos = 0;
        while (searchPos <= containerText.length - selectedText.length) {
          const hit = containerText.indexOf(selectedText, searchPos);
          if (hit < 0) break;
          total += 1;
          if (hit === charStart) foundIdx = total;
          searchPos = hit + Math.max(1, selectedText.length);
        }
        if (total > 0) {
          occurrenceTotal = total;
          occurrenceIndex = foundIdx ?? 1;
        }
      }
    }
  }

  const startNode = range.startContainer;
  const anchorEl: Element | null =
    startNode.nodeType === 3
      ? startNode.parentElement
      : (startNode as Element | null);
  const segEl =
    anchorEl?.closest<HTMLElement>(".segment-block[data-seg]") ??
    commonEl.closest<HTMLElement>(".segment-block[data-seg]");
  const subEl =
    anchorEl?.closest<HTMLElement>(".sub-segment-block[data-sub]") ??
    commonEl.closest<HTMLElement>(".sub-segment-block[data-sub]");

  const isReader = ctx.activeView === "reader" && ctx.currentMaamar !== null;
  const parsedSeg = segEl ? Number(segEl.dataset["seg"]) : NaN;
  const segIndex =
    Number.isFinite(parsedSeg) && parsedSeg > 0
      ? parsedSeg
      : isReader
        ? ctx.currentSegIndex
        : null;
  const parsedSub = subEl ? Number(subEl.dataset["sub"]) : NaN;
  const subIndex =
    Number.isFinite(parsedSub) && parsedSub > 0
      ? parsedSub
      : isReader
        ? ctx.currentSubSegIndex
        : null;

  let rawCharStart: number | null = null;
  let rawCharEnd: number | null = null;
  if (
    isReader &&
    segIndex !== null &&
    containerType === "makor"
  ) {
    const seg = ctx.currentMaamar.segments.find((s) => s.seg_index === segIndex);
    if (seg !== undefined && seg.source_raw !== "") {
      const sub =
        subIndex !== null && seg.editorial?.sub_segments !== undefined
          ? seg.editorial.sub_segments.find((x) => x.sub_index === subIndex)
          : undefined;
      if (sub !== undefined) {
        const mapped = locateSelectionInSource(
          seg.source_raw.slice(sub.raw_start, sub.raw_end),
          selectedText,
          { prefix: prefix ?? "", suffix: suffix ?? "", occurrenceIndex },
        );
        if (mapped !== null) {
          rawCharStart = sub.raw_start + mapped.rawCharStart;
          rawCharEnd = sub.raw_start + mapped.rawCharEnd;
        }
      } else {
        const mapped = locateSelectionInSource(seg.source_raw, selectedText, {
          prefix: prefix ?? "",
          suffix: suffix ?? "",
          occurrenceIndex,
        });
        if (mapped !== null) {
          rawCharStart = mapped.rawCharStart;
          rawCharEnd = mapped.rawCharEnd;
        }
      }
    }
  }

  const urlPath =
    ctx.activeView === "reader" && ctx.currentMaamar !== null && segIndex !== null
      ? ctx.buildMaamarUrl(ctx.currentMaamar.maamar_id, {
          seg: segIndex,
          sub: subIndex,
        })
      : window.location.pathname + window.location.search;

  return {
    selectedText,
    location: {
      view: ctx.activeView,
      urlPath,
      maamarId:
        ctx.activeView === "reader" && ctx.currentMaamar !== null
          ? ctx.currentMaamar.maamar_id
          : null,
      maamarHeaderHe:
        ctx.activeView === "reader" && ctx.currentMaamar !== null
          ? ctx.currentMaamar.title.header_he
          : null,
      segIndex,
      subIndex,
      targetType: "selection",
      containerType,
      charStart,
      charEnd,
      rawCharStart,
      rawCharEnd,
      occurrenceIndex,
      occurrenceTotal,
      prefix,
      suffix,
    },
  };
}

export function rememberPendingSelection(ctx: SelectionCaptureContext): void {
  const cap = captureDomSelection(ctx);
  if (cap !== null) {
    pendingSelectionCapture = { ts: Date.now(), data: cap };
  }
}

export function clearPendingSelection(): void {
  pendingSelectionCapture = null;
}

export function consumeActiveSelection(
  ctx: SelectionCaptureContext,
): CapturedSelection | null {
  const live = captureDomSelection(ctx);
  if (live !== null) {
    pendingSelectionCapture = null;
    return live;
  }
  if (
    pendingSelectionCapture !== null &&
    Date.now() - pendingSelectionCapture.ts < 2000
  ) {
    const cached = pendingSelectionCapture.data;
    pendingSelectionCapture = null;
    return cached;
  }
  pendingSelectionCapture = null;
  return null;
}
