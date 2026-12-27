import { useQuery } from "@tanstack/react-query";
import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import { attachBottomSheetSwipe } from "../../../bottom-sheet.ts";
import { maamarQueryOptions } from "../../data/queries.ts";
import {
  authorNameUi,
  formatHebrewYearDisplay,
  formatRefUi,
  getUiDir,
  getUiStrings,
  openExternalSourceLabelUi,
  providerLabelUi,
  sectionTitleUi,
  seferTitleUi,
  streamLabelUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import {
  getLastLineAnchorRect,
  getSlipAnchorEl,
  getSlipOverlapCitIds,
  registerSlipPopHandler,
  registerSlipPulseHandler,
  setSlipAnchorEl,
  setSlipOverlapCitIds,
} from "../../reader/popoverStore.ts";
import {
  clampSlipSize,
  computeSlipScrollDelta,
  extractPointedAnchorText,
  resolveSlipCardHeightStyle,
  shouldPulseOpenSlip,
  type OpenSlipTargetRef,
  type SlipSize,
} from "../../reader/slipHelpers.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type {
  Citation,
  CitationChainNode,
  CollectiveMotifWitness,
  Parallel,
  SelfRef,
  UnresolvedSearchLink,
} from "../../types/corpus.ts";
import {
  cssEscapeId,
  intToGematria,
  isSourceTextUnavailable,
  computeCitationOverlapPct,
  normalizeExternalUrl,
  safeHttpUrl,
  truncateAtWordBoundary,
} from "../../utils/format.ts";
import { getNumberedCitations } from "../../../ui-helpers.ts";
import {
  buildDisputationComparePairs,
  buildDiyukWordAlignmentWithVariant,
  buildExpoundersV2View,
  computeNoteToNotePointers,
  isLiturgyCitation,
} from "../../reader/engineAdapters.ts";
import {
  formatBiographicalBracket,
  groupParallelsByStance,
} from "../../lib/printParityTaxonomy.ts";
import { getCitationSealStatus } from "../../utils/sealStatus.ts";
import { ChainChips } from "../common/ChainChips.tsx";
import { HighlightedExcerpt } from "../common/HighlightedExcerpt.tsx";
import { MasterNameButton } from "../common/MasterNameButton.tsx";
import {
  ChevronEndIcon,
  ChevronStartIcon,
  CloseIcon,
  DiffIcon,
  DisputationIcon,
  ExpoundersIcon,
  ExternalLinkIcon,
  FlagIcon,
  InSeferIcon,
  LiturgyIcon,
  ParallelsIcon,
  PinInlineIcon,
  SearchIcon,
  StudyDeskIcon,
  VerificationSeal,
  VerifyShieldIcon,
  WitnessesIcon,
} from "../common/Icons.tsx";
import { SourceLicenseBar } from "../common/SourceLicenseBar.tsx";
import styles from "./CitationSlip.module.css";
import { DisputationCompareView } from "./DisputationCompareView.tsx";
import { DiyukWordDiff } from "./DiyukWordDiff.tsx";
import { InSeferSnippetRow } from "./InSeferSnippetRow.tsx";

type CitTabId = "witnesses" | "expounders" | "parallels" | "insefer" | "search" | "verify";
type ParTabId = "biur" | "verify";
type SrTabId = "context";

interface CardTabState {
  readonly citTab: CitTabId | null;
  readonly parTab: ParTabId | null;
  readonly srTab: SrTabId | null;
  readonly expanded: boolean;
  readonly diyukOpen: boolean | null;
  readonly disputationMode: boolean;
}

const EMPTY_CARD_TAB_STATE: CardTabState = {
  citTab: null,
  parTab: null,
  srTab: null,
  expanded: false,
  diyukOpen: null,
  disputationMode: false,
};

type SlipEntry =
  | {
      readonly kind: "cit";
      readonly key: string;
      readonly cit: Citation;
      readonly anchorIdx: number;
      readonly footnoteNum: number | null;
      readonly href: string;
    }
  | {
      readonly kind: "par";
      readonly key: string;
      readonly par: Parallel;
      readonly href: string;
    }
  | {
      readonly kind: "sr";
      readonly key: string;
      readonly sr: SelfRef;
      readonly href: string;
    };

interface SlipCoords {
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly tickX: number;
  readonly placedAbove: boolean;
}

const MOBILE_SLIP_BREAKPOINT = 720;
const MAX_STACK_PARENTS = 4;

function isPlainLeftClick(e: MouseEvent<HTMLElement>): boolean {
  return e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey;
}

function firstWordsSnippet(text: string | null | undefined, maxWords = 4): string {
  const cleaned = (text ?? "").replace(/\s+/g, " ").trim();
  if (cleaned === "") return "";
  const words = cleaned.split(" ");
  if (words.length <= maxWords) return cleaned;
  return `${words.slice(0, maxWords).join(" ")}…`;
}

function fallbackSearchLinksForCit(cit: Citation): readonly UnresolvedSearchLink[] {
  const q = (cit.display_ref_he ?? "").trim();
  if (q === "") return [];
  const enc = encodeURIComponent(q);
  return [
    {
      provider: "sefaria",
      label_he: "חפש בספריא",
      label_en: "Search Sefaria",
      url: `https://www.sefaria.org/search?q=${enc}`,
    },
    {
      provider: "wikisource_he",
      label_he: "חפש בויקיטקסט",
      label_en: "Search Hebrew Wikisource",
      url: `https://he.wikisource.org/w/index.php?search=${enc}`,
    },
    {
      provider: "web_search",
      label_he: "חיפוש בגוגל",
      label_en: "Google Search",
      url: `https://www.google.com/search?q=${encodeURIComponent(`"${q}"`)}`,
    },
  ];
}

function findFallbackAnchorEl(
  sheet: HTMLElement,
  cit: Citation | null,
  anchorIdx: number,
  par: Parallel | null,
  sr: SelfRef | null,
): HTMLElement | null {
  if (cit !== null) {
    const escaped = cssEscapeId(cit.citation_id);
    const exactAnchor = sheet.querySelector<HTMLElement>(
      `.cit-phrase[data-cit-id="${escaped}"][data-anchor-idx="${String(anchorIdx)}"], .cit-sup[data-cit-id="${escaped}"][data-anchor-idx="${String(anchorIdx)}"]`,
    );
    if (exactAnchor !== null) return exactAnchor;
    const byCit = sheet.querySelector<HTMLElement>(
      `.cit-phrase[data-cit-id="${escaped}"], .cit-sup[data-cit-id="${escaped}"]`,
    );
    if (byCit !== null) return byCit;
    return sheet.querySelector<HTMLElement>(`.heara-item[data-cit-id="${escaped}"]`);
  }
  if (par !== null) {
    const escaped = cssEscapeId(par.parallel_id);
    return sheet.querySelector<HTMLElement>(
      `.ayen-od-link[data-par-id="${escaped}"], .iyun-card [data-par-audit]`,
    );
  }
  if (sr !== null) {
    const escaped = cssEscapeId(sr.self_ref_id);
    return sheet.querySelector<HTMLElement>(`.self-ref-link[data-selfref-id="${escaped}"]`);
  }
  return null;
}

function highlightFullSourceSpan(sheet: HTMLElement, entry: SlipEntry): void {
  if (entry.kind === "cit") {
    const cid = entry.cit.citation_id;
    const escaped = cssEscapeId(cid);
    sheet.querySelectorAll<HTMLElement>(".cit-phrase").forEach((ph) => {
      const ids = (ph.dataset["citIds"] ?? ph.dataset["citId"] ?? "").split(" ");
      if (ids.includes(cid)) {
        ph.classList.add("cit-active");
      }
    });
    sheet.querySelectorAll<HTMLElement>(`.cit-sup[data-cit-id="${escaped}"]`).forEach((sup) => {
      sup.classList.add("cit-active");
    });
  } else if (entry.kind === "sr") {
    const escaped = cssEscapeId(entry.sr.self_ref_id);
    sheet
      .querySelectorAll<HTMLElement>(`.self-ref-link[data-selfref-id="${escaped}"]`)
      .forEach((node) => {
        node.classList.add("cit-active");
      });
  } else {
    const escaped = cssEscapeId(entry.par.parallel_id);
    sheet
      .querySelectorAll<HTMLElement>(`.ayen-od-link[data-par-id="${escaped}"]`)
      .forEach((node) => {
        node.classList.add("cit-active");
      });
  }
}

const SLIP_SIZE_STORAGE_KEY = "sm_citation_slip_size_v1";

function getSlipSizeBounds(): {
  readonly minWidth: number;
  readonly maxWidth: number;
  readonly minHeight: number;
  readonly maxHeight: number;
} {
  const sheet = document.getElementById("sefer-sheet");
  const sheetWidth = sheet?.getBoundingClientRect().width ?? window.innerWidth;
  const maxWidth = Math.max(260, sheetWidth - 32);
  const topBarBottom = document.querySelector(".top-bar")?.getBoundingClientRect().bottom ?? 48;
  const maxHeight = Math.max(200, Math.round(window.innerHeight - topBarBottom - 28));
  return {
    minWidth: Math.min(320, maxWidth),
    maxWidth,
    minHeight: 200,
    maxHeight,
  };
}

function loadSavedSlipSize(): SlipSize | null {
  try {
    const raw = window.localStorage.getItem(SLIP_SIZE_STORAGE_KEY);
    if (raw === null || raw === "") return null;
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null) return null;
    const rec = parsed as Record<string, unknown>;
    const w = rec["width"];
    const h = rec["height"];
    if (typeof w !== "number" || !Number.isFinite(w)) return null;
    const height = typeof h === "number" && Number.isFinite(h) ? h : null;
    return clampSlipSize({ width: w, height }, getSlipSizeBounds());
  } catch {
    return null;
  }
}

function saveSlipSize(size: SlipSize | null): void {
  try {
    if (size === null) {
      window.localStorage.removeItem(SLIP_SIZE_STORAGE_KEY);
    } else {
      window.localStorage.setItem(SLIP_SIZE_STORAGE_KEY, JSON.stringify(size));
    }
  } catch {
    // Ignore storage quota or private-browsing errors
  }
}

export const CitationSlip = memo(function CitationSlip(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const showNikud = useAppSelector((s) => s.showNikud);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);
  const cit = useAppSelector((s) => s.activeDrawerCit);
  const anchorIdx = useAppSelector((s) => s.activeDrawerAnchorIdx);
  const footnoteNum = useAppSelector((s) => s.activeDrawerFootnoteNum);
  const par = useAppSelector((s) => s.activeDrawerParallel);
  const sr = useAppSelector((s) => s.activeDrawerSelfRef);
  const sourcesByRef = useAppSelector((s) => s.sourcesByRef);
  const auditsById = useAppSelector((s) => s.auditsById);
  const collectiveMotifsById = useAppSelector((s) => s.collectiveMotifsById);
  const unresolvedById = useAppSelector((s) => s.unresolvedById);
  const unresolvedByCitId = useAppSelector((s) => s.unresolvedByCitId);
  const tocById = useAppSelector((s) => s.tocById);
  const maamarCache = useAppSelector((s) => s.maamarCache);
  const pinnedPanes = useAppSelector((s) => s.pinnedPanes);
  const inlinePopinSegs = useAppSelector((s) => s.inlinePopinSegs);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";

  const slipRef = useRef<HTMLDivElement | null>(null);
  const activeSpanRef = useRef<HTMLElement | null>(null);
  const resizeDragRef = useRef<{
    readonly startX: number;
    readonly startY: number;
    readonly startWidth: number;
    readonly startHeight: number;
    readonly isRtl: boolean;
    readonly axis: "both" | "y";
    lastSize: SlipSize | null;
  } | null>(null);
  const [customSize, setCustomSize] = useState<SlipSize | null>(() => loadSavedSlipSize());
  const [manualHeightKey, setManualHeightKey] = useState<string | null>(null);
  const [prevActiveKey, setPrevActiveKey] = useState<string>("");
  const prevCardHeightRef = useRef<{ key: string; height: number } | null>(null);
  const activeHeightAnimRef = useRef<{
    readonly anim: Animation;
    readonly cardEl: HTMLElement;
    readonly savedOverflow: string;
  } | null>(null);
  const activePulseAnimRef = useRef<Animation | null>(null);
  const skipNextHeightAnimRef = useRef(false);

  const cancelActiveHeightAnim = useCallback((): number | null => {
    const inFlight = activeHeightAnimRef.current;
    if (inFlight === null) return null;
    const visualH = inFlight.cardEl.getBoundingClientRect().height;
    activeHeightAnimRef.current = null;
    inFlight.anim.cancel();
    inFlight.cardEl.style.overflow = inFlight.savedOverflow;
    return visualH;
  }, []);

  const numberedCitations = useMemo(
    () => (currentMaamar !== null ? getNumberedCitations(currentMaamar) : []),
    [currentMaamar],
  );
  const notePointers = useMemo(
    () => computeNoteToNotePointers(numberedCitations),
    [numberedCitations],
  );

  const activeEntry: SlipEntry | null = useMemo(() => {
    if (cit !== null) {
      const aIdx = anchorIdx ?? 0;
      const allCits = currentMaamar?.citations ?? [];
      const fallbackNum = (() => {
        const i = allCits.findIndex((item) => item.citation_id === cit.citation_id);
        return i >= 0 ? i + 1 : null;
      })();
      const fNum = footnoteNum ?? fallbackNum;
      const href =
        currentMaamarId !== null && fNum !== null
          ? actions.buildMaamarUrl?.(currentMaamarId, {
              seg: cit.seg_index,
              footnote: String(fNum),
              anchor: aIdx > 0 ? aIdx : null,
            }) ?? ""
          : "";
      return {
        kind: "cit",
        key: `cit:${cit.citation_id}:${String(aIdx)}`,
        cit,
        anchorIdx: aIdx,
        footnoteNum: fNum,
        href,
      };
    }
    if (par !== null) {
      const href =
        currentMaamarId !== null
          ? actions.buildMaamarUrl?.(currentMaamarId, {
              seg: par.seg_index,
              parallel: par.parallel_id,
            }) ?? ""
          : "";
      return {
        kind: "par",
        key: `par:${par.parallel_id}`,
        par,
        href,
      };
    }
    if (sr !== null) {
      const href =
        currentMaamarId !== null
          ? actions.buildMaamarUrl?.(currentMaamarId, {
              seg: sr.seg_index,
              selfref: sr.self_ref_id,
            }) ?? ""
          : "";
      return {
        kind: "sr",
        key: `sr:${sr.self_ref_id}`,
        sr,
        href,
      };
    }
    return null;
  }, [actions, anchorIdx, cit, currentMaamar, currentMaamarId, footnoteNum, par, sr]);

  const activeKey = activeEntry?.key ?? "";

  const [tabStates, setTabStates] = useState<Readonly<Record<string, CardTabState>>>({});
  const [stackState, setStackState] = useState<{
    readonly maamarId: string | null;
    readonly activeKey: string;
    readonly parents: readonly SlipEntry[];
  }>({ maamarId: null, activeKey: "", parents: [] });

  if (prevActiveKey !== activeKey) {
    setPrevActiveKey(activeKey);
    if (manualHeightKey !== null) {
      setManualHeightKey(null);
    }
    const isPartOfCurrentStack =
      stackState.maamarId === currentMaamarId &&
      (stackState.activeKey === activeKey ||
        stackState.parents.some((p) => p.key === activeKey));
    if (stackState.parents.length > 0 && !isPartOfCurrentStack) {
      setStackState({ maamarId: null, activeKey: "", parents: [] });
    }
  }

  const contextParents = useMemo<readonly SlipEntry[]>(() => {
    if (activeEntry === null || stackState.maamarId !== currentMaamarId) {
      return [];
    }
    if (stackState.activeKey === activeKey) {
      return stackState.parents;
    }
    const existingIdx = stackState.parents.findIndex((p) => p.key === activeKey);
    if (existingIdx >= 0) {
      return stackState.parents.slice(0, existingIdx);
    }
    return [];
  }, [activeEntry, activeKey, currentMaamarId, stackState]);

  const rootAnchorEntry = contextParents.length > 0 ? contextParents[0] ?? activeEntry : activeEntry;

  const getTabState = useCallback(
    (key: string): CardTabState => tabStates[key] ?? EMPTY_CARD_TAB_STATE,
    [tabStates],
  );

  const patchTabState = useCallback(
    (key: string, updater: (prev: CardTabState) => CardTabState): void => {
      setTabStates((prev) => ({
        ...prev,
        [key]: updater(prev[key] ?? EMPTY_CARD_TAB_STATE),
      }));
    },
    [],
  );

  const pushNestedFromCard = useCallback(
    (fromEntry: SlipEntry, targetKey: string): void => {
      if (targetKey === "" || targetKey === fromEntry.key) return;
      const fromIdx = contextParents.findIndex((p) => p.key === fromEntry.key);
      const baseParents = fromIdx >= 0 ? contextParents.slice(0, fromIdx) : contextParents;
      const loopIdx = baseParents.findIndex((p) => p.key === targetKey);
      if (loopIdx >= 0) {
        setStackState({
          maamarId: currentMaamarId,
          activeKey: targetKey,
          parents: baseParents.slice(0, loopIdx),
        });
        return;
      }
      const nextParents = [...baseParents, fromEntry].slice(-MAX_STACK_PARENTS);
      setStackState({
        maamarId: currentMaamarId,
        activeKey: targetKey,
        parents: nextParents,
      });
    },
    [contextParents, currentMaamarId],
  );

  const popTopNested = useCallback((): boolean => {
    if (contextParents.length === 0) return false;
    const parent = contextParents[contextParents.length - 1];
    if (parent === undefined || parent.href === "") return false;
    const nextParents = contextParents.slice(0, -1);
    setManualHeightKey(null);
    setStackState({
      maamarId: currentMaamarId,
      activeKey: parent.key,
      parents: nextParents,
    });
    actions.navigate?.(parent.href);
    return true;
  }, [actions, contextParents, currentMaamarId]);

  const closeAllSlips = useCallback((): void => {
    setManualHeightKey(null);
    setStackState({ maamarId: null, activeKey: "", parents: [] });
    actions.closeDrawerByNav?.();
  }, [actions]);

  useEffect(() => {
    registerSlipPopHandler(() => popTopNested());
    return () => {
      registerSlipPopHandler(null);
    };
  }, [popTopNested]);

  const [coords, setCoords] = useState<SlipCoords | null>(null);
  const [isMobileViewport, setIsMobileViewport] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth < MOBILE_SLIP_BREAKPOINT : false,
  );

  // Self-ref target maamar lookup when active
  const srTargetMid =
    sr?.target_maamar_id !== undefined &&
    sr.target_maamar_id !== "" &&
    tocById[sr.target_maamar_id] !== undefined
      ? sr.target_maamar_id
      : null;
  const srTargetToc = srTargetMid !== null ? tocById[srTargetMid] : undefined;
  const srCachedTarget = srTargetMid !== null ? maamarCache[srTargetMid] : undefined;

  const { data: srQueriedTarget } = useQuery({
    ...maamarQueryOptions(srTargetMid ?? "slip-none", srTargetToc?.shard_path ?? ""),
    enabled: sr !== null && srTargetMid !== null && Boolean(srTargetToc?.shard_path),
    ...(srCachedTarget !== undefined ? { initialData: srCachedTarget } : {}),
  });

  useEffect(() => {
    if (srTargetMid !== null && srQueriedTarget !== undefined && srCachedTarget === undefined) {
      actions.cacheMaamar?.(srTargetMid, srQueriedTarget);
    }
  }, [actions, srCachedTarget, srQueriedTarget, srTargetMid]);

  const isOpen = activeEntry !== null;

  // Clear active highlight helper
  const clearSpanHighlight = useCallback((): void => {
    const prev = activeSpanRef.current;
    if (prev !== null) {
      prev.classList.remove("cit-active");
      prev.removeAttribute("aria-expanded");
      prev.removeAttribute("aria-controls");
      activeSpanRef.current = null;
    }
    const sheet = document.getElementById("sefer-sheet");
    if (sheet !== null) {
      sheet.querySelectorAll(".cit-active").forEach((node) => {
        node.classList.remove("cit-active");
      });
    }
  }, []);

  const recomputePosition = useCallback((): void => {
    if (activeEntry === null) return;
    const sheet = document.getElementById("sefer-sheet");
    const slipEl = slipRef.current;
    if (sheet === null || slipEl === null) return;

    const mobile = window.innerWidth < MOBILE_SLIP_BREAKPOINT;
    setIsMobileViewport(mobile);

    const anchorTarget = rootAnchorEntry ?? activeEntry;
    const anchorCit = anchorTarget.kind === "cit" ? anchorTarget.cit : null;
    const anchorCitIdx = anchorTarget.kind === "cit" ? anchorTarget.anchorIdx : 0;
    const anchorPar = anchorTarget.kind === "par" ? anchorTarget.par : null;
    const anchorSr = anchorTarget.kind === "sr" ? anchorTarget.sr : null;

    // Resolve origin element
    let anchorEl = getSlipAnchorEl();
    if (anchorEl === null || !sheet.contains(anchorEl)) {
      anchorEl = findFallbackAnchorEl(sheet, anchorCit, anchorCitIdx, anchorPar, anchorSr);
    } else if (anchorCit !== null) {
      const ids = (anchorEl.dataset["citIds"] ?? anchorEl.dataset["citId"] ?? "").split(" ");
      if (!ids.includes(anchorCit.citation_id)) {
        anchorEl = findFallbackAnchorEl(sheet, anchorCit, anchorCitIdx, anchorPar, anchorSr);
      }
    }

    clearSpanHighlight();
    if (anchorEl !== null) {
      anchorEl.classList.add("cit-active");
      anchorEl.setAttribute("aria-expanded", "true");
      anchorEl.setAttribute("aria-controls", "citation-slip");
      activeSpanRef.current = anchorEl;
    }
    highlightFullSourceSpan(sheet, anchorTarget);
    if (activeEntry.key !== anchorTarget.key) {
      highlightFullSourceSpan(sheet, activeEntry);
    }

    if (mobile) {
      setCoords(null);
      return;
    }

    const sheetRect = sheet.getBoundingClientRect();
    const maxSlipWidth = Math.max(260, sheetRect.width - 32);
    const defaultWidth = Math.min(544, maxSlipWidth);
    const topBarBottom = document.querySelector(".top-bar")?.getBoundingClientRect().bottom ?? 48;
    const maxSlipHeight = Math.max(200, Math.round(window.innerHeight - topBarBottom - 28));
    const slipWidth =
      customSize !== null
        ? clampSlipSize(customSize, {
            minWidth: Math.min(320, maxSlipWidth),
            maxWidth: maxSlipWidth,
            maxHeight: maxSlipHeight,
          }).width
        : defaultWidth;
    const slipHeight = slipEl.offsetHeight > 0 ? slipEl.offsetHeight : 220;

    if (anchorEl === null) {
      setCoords({
        left: Math.round((sheetRect.width - slipWidth) / 2),
        top: 24,
        width: slipWidth,
        tickX: Math.round(slipWidth / 2),
        placedAbove: false,
      });
      return;
    }

    const spanRect = getLastLineAnchorRect(anchorEl);
    const spaceBelow = window.innerHeight - spanRect.bottom;
    const spaceAbove = spanRect.top - topBarBottom;
    const shouldFlip =
      spaceBelow < Math.min(280, window.innerHeight * 0.36) && spaceAbove > spaceBelow;

    const top = shouldFlip
      ? Math.round(spanRect.top - sheetRect.top - slipHeight - 8)
      : Math.round(spanRect.bottom - sheetRect.top + 6);

    const spanRightInSheet = spanRect.right - sheetRect.left;
    const rawLeft = spanRightInSheet - slipWidth + 16;
    const left = Math.round(Math.max(16, Math.min(sheetRect.width - slipWidth - 16, rawLeft)));
    const spanCenterInSheet = (spanRect.left + spanRect.right) / 2 - sheetRect.left;
    const tickX = Math.round(Math.max(20, Math.min(slipWidth - 20, spanCenterInSheet - left)));

    setCoords({ left, top, width: slipWidth, tickX, placedAbove: shouldFlip });
  }, [activeEntry, clearSpanHighlight, customSize, rootAnchorEntry]);

  const scrollSlipIntoView = useCallback((): void => {
    const slipEl = slipRef.current;
    const sheet = document.getElementById("sefer-sheet");
    if (slipEl === null || sheet === null) return;

    const slipRect = slipEl.getBoundingClientRect();
    let spanTop = Number.POSITIVE_INFINITY;
    for (const el of sheet.querySelectorAll<HTMLElement>(".cit-active")) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      if (r.top < spanTop) spanTop = r.top;
    }
    if (!Number.isFinite(spanTop)) {
      const fallback = activeSpanRef.current?.getBoundingClientRect();
      if (fallback !== undefined && (fallback.width > 0 || fallback.height > 0)) {
        spanTop = fallback.top;
      } else {
        spanTop = slipRect.top;
      }
    }

    const topBarBottom =
      document.querySelector(".top-bar")?.getBoundingClientRect().bottom ?? 48;
    const delta = computeSlipScrollDelta({
      slipTop: slipRect.top,
      slipBottom: slipRect.bottom,
      spanTop,
      topBarBottom,
      viewportHeight: window.innerHeight,
    });
    if (delta > 0) {
      const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.scrollBy({
        top: delta,
        behavior: prefersReduced ? "auto" : "smooth",
      });
    }
  }, []);

  useLayoutEffect(() => {
    if (!isOpen) {
      clearSpanHighlight();
      setSlipAnchorEl(null);
      setSlipOverlapCitIds([]);
      // Reset stale coordinates before paint so reopening never flashes at the old position.
      // eslint-disable-next-line @eslint-react/set-state-in-effect
      setCoords(null);
      return;
    }
    recomputePosition();
    const rafId = requestAnimationFrame(recomputePosition);
    return () => {
      cancelAnimationFrame(rafId);
    };
  }, [isOpen, activeKey, contextParents.length, tabStates, recomputePosition, clearSpanHighlight]);

  const pulseActiveCard = useCallback((): void => {
    const cardEl = slipRef.current?.querySelector<HTMLElement>('aside[data-slip-role="active"]');
    if (cardEl === null || cardEl === undefined) return;
    if (activePulseAnimRef.current !== null) {
      activePulseAnimRef.current.cancel();
      activePulseAnimRef.current = null;
    }
    if (
      window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
      typeof cardEl.animate !== "function"
    ) {
      return;
    }
    cardEl.setAttribute("data-slip-pulse", "true");
    const anim = cardEl.animate(
      [
        { transform: "scale(1)", boxShadow: "var(--e1)" },
        {
          transform: "scale(1.018)",
          boxShadow: "0 0 0 3px color-mix(in srgb, var(--slate) 32%, transparent), var(--e2)",
        },
        { transform: "scale(1)", boxShadow: "var(--e1)" },
      ],
      {
        duration: 280,
        easing: "cubic-bezier(0.22, 1, 0.36, 1)",
      },
    );
    activePulseAnimRef.current = anim;
    const cleanup = (): void => {
      if (activePulseAnimRef.current === anim) {
        activePulseAnimRef.current = null;
        cardEl.removeAttribute("data-slip-pulse");
      }
    };
    anim.onfinish = cleanup;
    anim.oncancel = cleanup;
  }, []);

  const openTargetRef = useMemo<OpenSlipTargetRef | null>(() => {
    if (activeEntry === null) return null;
    if (activeEntry.kind === "cit") return { kind: "cit", id: activeEntry.cit.citation_id };
    if (activeEntry.kind === "par") return { kind: "par", id: activeEntry.par.parallel_id };
    return { kind: "sr", id: activeEntry.sr.self_ref_id };
  }, [activeEntry]);

  useEffect(() => {
    let rafId: number | null = null;
    registerSlipPulseHandler((clicked) => {
      if (!shouldPulseOpenSlip(openTargetRef, clicked)) return false;
      if (rafId !== null) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        rafId = null;
        recomputePosition();
        scrollSlipIntoView();
      });
      pulseActiveCard();
      return true;
    });
    return () => {
      registerSlipPulseHandler(null);
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
      if (activePulseAnimRef.current !== null) {
        activePulseAnimRef.current.cancel();
        activePulseAnimRef.current = null;
      }
    };
  }, [openTargetRef, pulseActiveCard, recomputePosition, scrollSlipIntoView]);

  useLayoutEffect(() => {
    if (!isOpen || isMobileViewport) {
      cancelActiveHeightAnim();
      prevCardHeightRef.current = null;
      return;
    }
    const cardEl = slipRef.current?.querySelector<HTMLElement>('aside[data-slip-role="active"]');
    if (cardEl === null || cardEl === undefined) return;

    const inFlightEl = activeHeightAnimRef.current?.cardEl ?? null;
    const visualH = cancelActiveHeightAnim();
    const isSameAnimCard = inFlightEl === cardEl;

    const targetH = Math.round(cardEl.getBoundingClientRect().height);
    const prev = prevCardHeightRef.current;
    prevCardHeightRef.current = { key: activeKey, height: targetH };

    if (skipNextHeightAnimRef.current) {
      skipNextHeightAnimRef.current = false;
      return;
    }
    if (prev?.key !== activeKey || resizeDragRef.current !== null) {
      return;
    }

    const fromH = isSameAnimCard && visualH !== null ? Math.round(visualH) : prev.height;
    if (Math.abs(targetH - fromH) < 4) return;
    if (
      window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
      typeof cardEl.animate !== "function"
    ) {
      return;
    }

    const savedOverflow = cardEl.style.overflow;
    cardEl.style.overflow = "hidden";
    const anim = cardEl.animate(
      [{ height: `${String(fromH)}px` }, { height: `${String(targetH)}px` }],
      {
        duration: 220,
        easing: "cubic-bezier(0.22, 1, 0.36, 1)",
      },
    );
    const record = { anim, cardEl, savedOverflow };
    activeHeightAnimRef.current = record;
    const cleanup = (): void => {
      if (activeHeightAnimRef.current === record) {
        activeHeightAnimRef.current = null;
        cardEl.style.overflow = savedOverflow;
      }
    };
    anim.onfinish = () => {
      cleanup();
      recomputePosition();
      scrollSlipIntoView();
    };
    anim.oncancel = cleanup;
  }, [
    isOpen,
    isMobileViewport,
    activeKey,
    contextParents.length,
    tabStates,
    customSize?.height,
    manualHeightKey,
    cancelActiveHeightAnim,
    recomputePosition,
    scrollSlipIntoView,
  ]);

  useEffect(() => {
    return () => {
      cancelActiveHeightAnim();
    };
  }, [cancelActiveHeightAnim]);

  // Desktop: if the popup extends below the viewport, smoothly scroll down so
  // both the entire popup and the entire highlighted source span are visible.
  useEffect(() => {
    if (!isOpen || isMobileViewport) return;
    let raf1 = 0;
    let raf2 = 0;
    raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => {
        // When a height animation is in flight, anim.onfinish scrolls using the final height.
        if (activeHeightAnimRef.current !== null) return;
        scrollSlipIntoView();
      });
    });
    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
    };
  }, [isOpen, isMobileViewport, activeKey, contextParents.length, tabStates, scrollSlipIntoView]);

  // Mobile: scroll origin span into top fifth when slip opens, and attach swipe-to-dismiss
  useEffect(() => {
    if (!isOpen || !isMobileViewport) return;
    const anchorEl = activeSpanRef.current;
    if (anchorEl !== null) {
      const rect = anchorEl.getBoundingClientRect();
      const targetTop = Math.round(window.innerHeight * 0.2);
      if (rect.top < 64 || rect.top > window.innerHeight * 0.45) {
        window.scrollBy({
          top: rect.top - targetTop,
          behavior: "smooth",
        });
      }
    }
    const slipEl = slipRef.current;
    if (slipEl === null) return;
    const swipe = attachBottomSheetSwipe(slipEl, {
      scrollEl: slipEl.querySelector<HTMLElement>("[data-slip-scroll]"),
      handleSelector: "[data-slip-header]",
      onDismiss: () => {
        if (!popTopNested()) {
          closeAllSlips();
        }
      },
    });
    return () => {
      swipe?.destroy();
    };
  }, [closeAllSlips, isMobileViewport, isOpen, activeKey, popTopNested]);

  // Reposition on window resize
  useEffect(() => {
    if (!isOpen) return;
    const onWinResize = (): void => {
      recomputePosition();
    };
    window.addEventListener("resize", onWinResize, { passive: true });
    return () => {
      window.removeEventListener("resize", onWinResize);
    };
  }, [isOpen, recomputePosition]);

  const startResizePointerDown = useCallback(
    (e: React.PointerEvent<HTMLElement>, axis: "both" | "y"): void => {
      if (e.button !== 0 || isMobileViewport) return;
      const slipEl = slipRef.current;
      const cardEl = e.currentTarget.closest<HTMLElement>("aside");
      if (slipEl === null || cardEl === null) return;
      e.preventDefault();
      e.stopPropagation();
      cancelActiveHeightAnim();
      e.currentTarget.setPointerCapture(e.pointerId);
      resizeDragRef.current = {
        startX: e.clientX,
        startY: e.clientY,
        startWidth: slipEl.getBoundingClientRect().width,
        startHeight: cardEl.getBoundingClientRect().height,
        isRtl: getComputedStyle(e.currentTarget).direction === "rtl",
        axis,
        lastSize: null,
      };
    },
    [cancelActiveHeightAnim, isMobileViewport],
  );

  const handleResizePointerDown = useCallback(
    (e: React.PointerEvent<HTMLButtonElement>): void => {
      startResizePointerDown(e, "both");
    },
    [startResizePointerDown],
  );

  const handleResizeBottomPointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>): void => {
      startResizePointerDown(e, "y");
    },
    [startResizePointerDown],
  );

  const handleResizePointerMove = useCallback(
    (e: React.PointerEvent<HTMLElement>): void => {
      const drag = resizeDragRef.current;
      if (drag === null) return;
      e.preventDefault();
      e.stopPropagation();
      const dx =
        drag.axis === "y"
          ? 0
          : drag.isRtl
            ? drag.startX - e.clientX
            : e.clientX - drag.startX;
      const dy = e.clientY - drag.startY;
      const next = clampSlipSize(
        { width: drag.startWidth + dx, height: drag.startHeight + dy },
        getSlipSizeBounds(),
      );
      drag.lastSize = next;
      setManualHeightKey(activeKey);
      setCustomSize(next);
    },
    [activeKey],
  );

  const handleResizePointerEnd = useCallback(
    (e: React.PointerEvent<HTMLElement>): void => {
      const drag = resizeDragRef.current;
      if (drag === null) return;
      e.stopPropagation();
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
      if (drag.lastSize !== null) {
        saveSlipSize(drag.lastSize);
        requestAnimationFrame(() => {
          scrollSlipIntoView();
        });
      }
      resizeDragRef.current = null;
    },
    [scrollSlipIntoView],
  );

  const handleResizeReset = useCallback((e: MouseEvent<HTMLElement>): void => {
    e.stopPropagation();
    setManualHeightKey(null);
    setCustomSize(null);
    saveSlipSize(null);
  }, []);

  const handleResizeKeyDown = useCallback(
    (e: KeyboardEvent<HTMLButtonElement>): void => {
      if (isMobileViewport) return;
      const step = e.shiftKey ? 48 : 24;
      const isRtl = getComputedStyle(e.currentTarget).direction === "rtl";
      let dw = 0;
      let dh = 0;
      if (e.key === "ArrowRight") dw = isRtl ? -step : step;
      else if (e.key === "ArrowLeft") dw = isRtl ? step : -step;
      else if (e.key === "ArrowDown") dh = step;
      else if (e.key === "ArrowUp") dh = -step;
      else if (e.key === "Enter" || e.key === "Home") {
        e.preventDefault();
        setManualHeightKey(null);
        setCustomSize(null);
        saveSlipSize(null);
        return;
      } else {
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      const slipEl = slipRef.current;
      const cardEl = e.currentTarget.closest<HTMLElement>("aside");
      if (slipEl === null || cardEl === null) return;
      const preserveSavedHeight = dh === 0 && manualHeightKey !== activeKey;
      const baseHeight =
        manualHeightKey === activeKey
          ? (customSize?.height ?? cardEl.getBoundingClientRect().height)
          : preserveSavedHeight
            ? (customSize?.height ?? null)
            : cardEl.getBoundingClientRect().height;
      const next = clampSlipSize(
        {
          width: (customSize?.width ?? slipEl.getBoundingClientRect().width) + dw,
          height: baseHeight !== null ? baseHeight + dh : null,
        },
        getSlipSizeBounds(),
      );
      const heightChanged = next.height !== (customSize?.height ?? null);
      if (!preserveSavedHeight && (heightChanged || manualHeightKey !== activeKey)) {
        skipNextHeightAnimRef.current = true;
        setManualHeightKey(activeKey);
      }
      setCustomSize(next);
      saveSlipSize(next);
      if (dh > 0) {
        requestAnimationFrame(() => {
          scrollSlipIntoView();
        });
      }
    },
    [activeKey, customSize, isMobileViewport, manualHeightKey, scrollSlipIntoView],
  );

  const handleTabListKeyDown = useCallback((e: KeyboardEvent<HTMLDivElement>): void => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const tabs = Array.from(
      e.currentTarget.querySelectorAll<HTMLButtonElement>('button[role="tab"]'),
    );
    if (tabs.length < 2) return;
    const idx = tabs.findIndex((btn) => btn === document.activeElement);
    if (idx < 0) return;
    e.preventDefault();
    const step =
      document.dir === "ltr" || getComputedStyle(e.currentTarget).direction === "ltr"
        ? e.key === "ArrowRight"
          ? 1
          : -1
        : e.key === "ArrowLeft"
          ? 1
          : -1;
    const nextBtn = tabs[(idx + step + tabs.length) % tabs.length];
    nextBtn?.focus();
    nextBtn?.click();
  }, []);

  if (activeEntry === null) return null;

  const overlapIds = activeEntry.kind === "cit" ? getSlipOverlapCitIds() : [];
  const overlapIdx = activeEntry.kind === "cit" ? overlapIds.indexOf(activeEntry.cit.citation_id) : -1;

  // Newest slip is stacked FIRST (visually ABOVE previous context slips)
  const displayEntries: readonly { readonly entry: SlipEntry; readonly isTop: boolean }[] = [
    { entry: activeEntry, isTop: true },
    ...[...contextParents].reverse().map((p) => ({ entry: p, isTop: false })),
  ];

  const hasContext = contextParents.length > 0;
  const stackCls = [
    styles["slipStack"] ?? "",
    hasContext ? (styles["hasContext"] ?? "") : "",
    "no-print",
  ]
    .filter(Boolean)
    .join(" ");

  const inlineStyle: Record<string, string> | undefined =
    !isMobileViewport && coords !== null
      ? {
          left: `${String(coords.left)}px`,
          top: `${String(coords.top)}px`,
          width: `${String(coords.width)}px`,
          "--tick-x": `${String(coords.tickX)}px`,
        }
      : undefined;

  const renderCitationCardBody = (
    entry: Extract<SlipEntry, { readonly kind: "cit" }>,
    isTopCard: boolean,
    titleId: string,
  ): ReactNode => {
    const c = entry.cit;
    const cardTabs = getTabState(entry.key);
    const activeCitTab = cardTabs.citTab;
    const isExcerptExpanded = cardTabs.expanded;

    const normAnchorIdx =
      entry.anchorIdx > 0 && c.extra_anchors?.[entry.anchorIdx - 1] ? entry.anchorIdx : 0;
    const activeExtra = normAnchorIdx > 0 ? c.extra_anchors?.[normAnchorIdx - 1] : undefined;
    const rawExcerpt =
      (normAnchorIdx > 0 && activeExtra?.excerpt_he
        ? activeExtra.excerpt_he
        : c.canonical_excerpt_he) ?? "";
    const activeQuoteSpans = normAnchorIdx > 0 ? activeExtra?.quote_spans : c.quote_spans;
    const activeDiyukSpan = !(normAnchorIdx > 0 && activeExtra?.excerpt_he)
      ? c.diyuk_check?.diyuk_span
      : null;

    const isUnavail = isSourceTextUnavailable(c);
    const unres =
      (c.unresolved_source_id !== undefined && c.unresolved_source_id !== ""
        ? unresolvedById[c.unresolved_source_id]
        : undefined) ??
      unresolvedByCitId[c.citation_id] ??
      null;

    const otherAppearances =
      c.sefaria_ref !== undefined && c.sefaria_ref !== ""
        ? (sourcesByRef[c.sefaria_ref] ?? []).filter((a) => a.maamar_id !== currentMaamarId)
        : [];

    const motifEntry =
      c.motif_id !== undefined && c.motif_id !== "" ? collectiveMotifsById[c.motif_id] : undefined;

    const inlineWitnesses = c.collective_witnesses ?? [];
    const indexByRef = new Map<string, CollectiveMotifWitness>();
    for (const w of motifEntry?.witnesses ?? []) {
      if (w.sefaria_ref) indexByRef.set(w.sefaria_ref, w);
    }
    const mergedAdditionalWitnesses = inlineWitnesses.map((cw) => {
      const idxW = cw.sefaria_ref ? indexByRef.get(cw.sefaria_ref) : undefined;
      const mergedQuoteSpans = idxW?.quote_spans ?? cw.quote_spans;
      return {
        ...idxW,
        ...cw,
        canonical_excerpt_he: idxW?.canonical_excerpt_he || cw.canonical_excerpt_he || "",
        ...(mergedQuoteSpans !== undefined ? { quote_spans: mergedQuoteSpans } : {}),
      };
    });

    const motifCrossOccs = (motifEntry?.occurrences ?? []).filter(
      (occ) => !(occ.maamar_id === currentMaamarId && occ.citation_id === c.citation_id),
    );

    const cRef = c.sefaria_ref ?? "";
    const relatedParallels = (currentMaamar?.parallels ?? []).filter(
      (p) => (cRef !== "" && (p.shared_anchors ?? []).includes(cRef)) || p.seg_index === c.seg_index,
    );

    const refUi = formatRefUi(c.sefaria_ref, c.display_ref_he);
    const dialogTitle = isUnavail ? dict.drawerUnavailTitle(refUi) : dict.drawerCitTitle(refUi);
    const sealStatus = getCitationSealStatus(c);
    const primaryUrl = normalizeExternalUrl(c.source_url ?? c.sefaria_url);
    const prov = c.source_provider ?? "sefaria";
    const extTooltip =
      prov === "sefaria"
        ? dict.openFullChapterSefaria.replace(/\s*↗$/, "")
        : dict.openSourceOnProvider(providerLabelUi(uiLang, prov)).replace(/\s*↗$/, "");
    const extShortLabel =
      prov === "sefaria"
        ? dict.slipOpenSefariaShort
        : dict.slipOpenSourceShort(providerLabelUi(uiLang, prov));
    const allCitations = currentMaamar?.citations ?? [];
    const currentCitIdx = allCitations.findIndex((item) => item.citation_id === c.citation_id);

    const auditId = c.verification?.audit_id ?? "";
    const audit = auditId !== "" ? auditsById[auditId] : undefined;
    const overlapPct = computeCitationOverlapPct(c, audit);

    const witnessCount = mergedAdditionalWitnesses.length + (c.quoted_in_witnesses?.length ?? 0);
    const expoundersCount = c.expounding_sources?.length ?? 0;
    const parallelsCount = relatedParallels.length;
    const inSeferCount = otherAppearances.length + motifCrossOccs.length;

    const tabs: { readonly id: CitTabId; readonly label: string; readonly icon: ReactNode }[] = [];
    if (witnessCount > 0) {
      tabs.push({ id: "witnesses", label: dict.slipTabWitnesses(witnessCount), icon: <WitnessesIcon size={12} /> });
    }
    if (expoundersCount > 0) {
      tabs.push({ id: "expounders", label: dict.slipTabExpounders(expoundersCount), icon: <ExpoundersIcon size={12} /> });
    }
    if (parallelsCount > 0) {
      tabs.push({ id: "parallels", label: dict.slipTabParallels(parallelsCount), icon: <ParallelsIcon size={12} /> });
    }
    if (inSeferCount > 0) {
      tabs.push({ id: "insefer", label: dict.slipTabInSefer(inSeferCount), icon: <InSeferIcon size={12} /> });
    }
    if (isUnavail) {
      tabs.push({ id: "search", label: dict.slipTabSearch, icon: <SearchIcon size={12} /> });
    }
    tabs.push({ id: "verify", label: dict.slipTabVerification, icon: <VerifyShieldIcon size={12} /> });

    const firstVia = c.cited_via?.[0];
    const viaHref =
      firstVia !== undefined ? actions.findChainTargetHref?.(firstVia) ?? null : null;

    const longExcerpt = rawExcerpt.length > 420;
    const searchLinks =
      unres?.search_links && unres.search_links.length > 0
        ? unres.search_links
        : fallbackSearchLinksForCit(c);
    const leads = unres?.candidate_leads ?? [];

    const closeBtnTitle = isTopCard && hasContext ? dict.slipCloseNestedLabel : dict.closeAria;
    const handleCloseClick = (): void => {
      if (isTopCard && hasContext) {
        popTopNested();
      } else {
        closeAllSlips();
      }
    };

    const handleChainNavigate = (node: CitationChainNode): void => {
      if (node.citation_id !== undefined && node.citation_id !== "") {
        pushNestedFromCard(entry, `cit:${node.citation_id}:0`);
      }
    };

    const earlierNoteNum = notePointers[c.citation_id];
    const earlierCit =
      earlierNoteNum !== undefined
        ? numberedCitations.find((nc) => nc._num === earlierNoteNum)
        : undefined;
    const earlierNoteHref =
      earlierCit !== undefined && currentMaamarId !== null
        ? actions.buildMaamarUrl?.(currentMaamarId, {
            seg: earlierCit.seg_index,
            footnote: String(earlierCit._num),
          }) ?? ""
        : "";

    const activeAnchor = activeExtra ?? c.source_anchor;
    const quoteExactHe = (activeAnchor?.exact_text ?? "").trim();
    const canShowDiyukDiff =
      !isUnavail && quoteExactHe !== "" && rawExcerpt.trim() !== "";
    const isDiyukOpen = canShowDiyukDiff && cardTabs.diyukOpen === true;
    const quoteDisplayHe = isDiyukOpen
      ? extractPointedAnchorText(
          currentMaamar,
          c.seg_index,
          activeAnchor?.char_start,
          activeAnchor?.char_end,
          quoteExactHe,
          showNikud,
        )
      : quoteExactHe;
    const diyukAlignment = isDiyukOpen
      ? buildDiyukWordAlignmentWithVariant(
          quoteDisplayHe,
          rawExcerpt,
          {
            explicitKind: c.diyuk_check?.girsa_variant_kind,
            hasVerbalDiyuk: c.diyuk_check?.has_verbal_diyuk,
            diyukPhraseInSefaria: c.diyuk_check?.diyuk_phrase_in_sefaria,
            usageRole: c.usage_role,
            girsaNoteHe: [c.diyuk_check?.girsa_variant_note_he ?? "", c.girsa_note_he ?? ""]
              .filter(Boolean)
              .join(" "),
          },
          activeQuoteSpans,
        )
      : null;
    const isLiturgy = isLiturgyCitation(c);
    const expoundersV2 =
      activeCitTab === "expounders" ? buildExpoundersV2View(c.expounding_sources) : null;
    const expounderDisputations =
      activeCitTab === "expounders"
        ? buildDisputationComparePairs({ maamar: currentMaamar, citation: c })
        : [];

    const citPaneId = `cit:${c.citation_id}`;
    const isPinnedDesk = pinnedPanes.some((pane) => pane.id === citPaneId);
    const isPinnedPopin = (inlinePopinSegs[c.seg_index] ?? []).some(
      (pane) => pane.id === citPaneId,
    );

    const handleTogglePinCit = (mode: "desk" | "popin"): void => {
      if (currentMaamarId === null) return;
      if (mode === "desk" && isPinnedDesk) {
        actions.unpinStudyPane?.(citPaneId);
        return;
      }
      if (mode === "popin" && isPinnedPopin) {
        actions.unpinStudyPane?.(citPaneId, c.seg_index);
        return;
      }
      const parallelLinks = relatedParallels.map((p) => ({
        id: `par:${p.parallel_id}`,
        labelHe: formatRefUi(p.sefaria_ref, p.display_ref_he),
        metaText: streamLabelUi(uiLang, p.target_work),
        href:
          actions.buildMaamarUrl?.(currentMaamarId, {
            seg: p.seg_index,
            parallel: p.parallel_id,
          }) ?? `/maamar/${encodeURIComponent(currentMaamarId)}/${String(p.seg_index)}?parallel=${encodeURIComponent(p.parallel_id)}`,
      }));
      const inSeferLinks = [
        ...otherAppearances.map((a, idx) => {
          const te = tocById[a.maamar_id];
          const secLbl = te
            ? sectionTitleUi(uiLang, te.section_id ?? "", a.section_title_he ?? "")
            : a.section_title_he ?? "";
          const yrLbl = yearDisplayUi(uiLang, a.year_he ?? "", te?.year_numeric);
          return {
            id: `app:${a.maamar_id}:${String(a.seg_index)}:${String(idx)}`,
            labelHe: a.maamar_header_he ?? te?.header_he ?? a.maamar_id,
            metaText: [secLbl, yrLbl].filter(Boolean).join(" · "),
            href:
              actions.buildMaamarUrl?.(a.maamar_id, { seg: a.seg_index }) ??
              `/maamar/${encodeURIComponent(a.maamar_id)}/${String(a.seg_index)}`,
          };
        }),
        ...motifCrossOccs.map((occ, idx) => {
          const te = tocById[occ.maamar_id];
          const secLbl = te
            ? sectionTitleUi(uiLang, te.section_id ?? "", occ.section_title_he)
            : occ.section_title_he;
          const yrLbl = yearDisplayUi(uiLang, occ.year_he, occ.year_numeric ?? te?.year_numeric);
          return {
            id: `motif:${occ.maamar_id}:${String(occ.seg_index)}:${String(idx)}`,
            labelHe: occ.maamar_header_he,
            metaText: [secLbl, yrLbl].filter(Boolean).join(" · "),
            href:
              actions.buildMaamarUrl?.(occ.maamar_id, {
                seg: occ.seg_index,
                footnote: occ.citation_id ?? null,
              }) ?? `/maamar/${encodeURIComponent(occ.maamar_id)}/${String(occ.seg_index)}`,
          };
        }),
      ];
      actions.pinStudyPane?.(
        {
          id: citPaneId,
          kind: "citation",
          maamarId: currentMaamarId,
          segIndex: c.seg_index,
          titleHe: refUi,
          subMetaHe: c.category ?? "",
          excerptHe: isUnavail
            ? (c.source_anchor?.exact_text ?? "")
            : rawExcerpt.slice(0, 650),
          ...(c.biur_note_he !== undefined && c.biur_note_he !== ""
            ? { noteHe: c.biur_note_he }
            : {}),
          ...(primaryUrl !== "" ? { externalUrl: primaryUrl } : {}),
          ...(parallelLinks.length > 0 ? { parallelLinks } : {}),
          ...(inSeferLinks.length > 0 ? { inSeferLinks } : {}),
          collapsed: false,
        },
        mode,
      );
    };

    return (
      <>
        <div className={styles["header"] ?? ""} data-slip-header="1" dir={dir}>
          <div className={styles["sourceLead"] ?? ""}>
            <h3 id={titleId} className={styles["title"] ?? ""} dir="rtl">
              <VerificationSeal status={sealStatus} size={14} />
              <span className="sr-only">{dialogTitle}</span>
              <span aria-hidden="true">{refUi}</span>
            </h3>
            {isLiturgy && (
              <span className="category-badge-liturgy" data-cit-category="liturgy" dir={dir}>
                <LiturgyIcon size={11} />
                {uiLang === "en" ? dict.liturgyCategoryEn : dict.liturgyCategoryHe}
              </span>
            )}
            {c.citation_mode === "implicit_allusion" && (
              <span
                className="implicit-allusion-badge"
                data-implicit-allusion-badge="1"
                dir={dir}
              >
                {dict.implicitAllusionBadge}
              </span>
            )}
            {firstVia !== undefined &&
              (viaHref !== null ? (
                <a
                  className={styles["chainCrumb"] ?? ""}
                  href={viaHref}
                  dir="rtl"
                  onClick={(e) => {
                    if (isPlainLeftClick(e) && firstVia.citation_id !== undefined) {
                      pushNestedFromCard(entry, `cit:${firstVia.citation_id}:0`);
                    }
                  }}
                >
                  ({firstVia.display_he ?? firstVia.sefaria_ref ?? ""})
                </a>
              ) : (
                <span className={styles["chainCrumb"] ?? ""} dir="rtl">
                  ({firstVia.display_he ?? firstVia.sefaria_ref ?? ""})
                </span>
              ))}
          </div>

          <div className={styles["headerActions"] ?? ""}>
            {canShowDiyukDiff && (
              <button
                type="button"
                className={`${styles["headerBtn"] ?? ""}${isDiyukOpen ? ` ${styles["headerBtnActive"] ?? ""}` : ""}`}
                data-toggle-diyuk="1"
                aria-expanded={isDiyukOpen}
                title={dict.diyukDiffToggleBtn}
                onClick={() => {
                  patchTabState(entry.key, (prev) => ({
                    ...prev,
                    diyukOpen: !(prev.diyukOpen === true),
                  }));
                }}
              >
                <DiffIcon size={13} />
                <span>{dict.diyukDiffToggleBtn}</span>
              </button>
            )}
            <button
              type="button"
              className={`${styles["headerBtn"] ?? ""}${isPinnedDesk ? ` ${styles["headerBtnActive"] ?? ""}` : ""}`}
              data-pin-desk="1"
              aria-pressed={isPinnedDesk}
              title={dict.pinToStudyDeskBtn}
              aria-label={dict.pinToStudyDeskBtn}
              onClick={() => {
                handleTogglePinCit("desk");
              }}
            >
              <StudyDeskIcon size={14} />
            </button>
            <button
              type="button"
              className={`${styles["headerBtn"] ?? ""}${isPinnedPopin ? ` ${styles["headerBtnActive"] ?? ""}` : ""}`}
              data-pin-popin="1"
              aria-pressed={isPinnedPopin}
              title={dict.pinInlinePopinBtn}
              aria-label={dict.pinInlinePopinBtn}
              onClick={() => {
                handleTogglePinCit("popin");
              }}
            >
              <PinInlineIcon size={14} />
            </button>
            {primaryUrl !== "" && (
              <a
                className={styles["headerBtn"] ?? ""}
                href={primaryUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={extTooltip}
                aria-label={extTooltip}
              >
                <span>{extShortLabel}</span>
                <ExternalLinkIcon size={14} />
              </a>
            )}

            <button
              type="button"
              className={styles["headerBtn"] ?? ""}
              title={closeBtnTitle}
              aria-label={closeBtnTitle}
              onClick={handleCloseClick}
            >
              <CloseIcon size={14} />
            </button>
          </div>
        </div>

        {(() => {
          const childLinks = (c.chain_children ?? [])
            .map((ch, idx) => {
              const chLabel = formatRefUi(ch.sefaria_ref, ch.display_he);
              if (chLabel === "") return null;
              const chHref = actions.findChainTargetHref?.(ch) ?? null;
              const chId = ch.citation_id;
              const chCit =
                chId !== undefined && chId !== ""
                  ? allCitations.find((item) => item.citation_id === chId)
                  : undefined;
              const chSnippet = firstWordsSnippet(
                chCit?.source_anchor?.exact_text || chCit?.canonical_excerpt_he,
              );
              return { key: `${chId ?? chLabel}-${String(idx)}`, chId, chLabel, chHref, chSnippet };
            })
            .filter((item): item is NonNullable<typeof item> => item !== null);
          const hasOverlap = isTopCard && overlapIds.length > 1 && overlapIdx >= 0;
          const viaLabel = (firstVia?.display_he ?? firstVia?.sefaria_ref ?? "").trim();
          const showVia = hasOverlap && viaLabel !== "";
          const showChildren = childLinks.length > 0;
          if (!hasOverlap && !showChildren) return null;

          const otherOverlapIds = overlapIds.filter((id) => id !== c.citation_id);
          const otherLinks =
            !showVia && !showChildren && hasOverlap
              ? otherOverlapIds
                  .map((id) => {
                    const targetIdx = allCitations.findIndex((item) => item.citation_id === id);
                    const otherCit = targetIdx >= 0 ? allCitations[targetIdx] : undefined;
                    if (otherCit === undefined) return null;
                    const otherRef = formatRefUi(otherCit.sefaria_ref, otherCit.display_ref_he);
                    const otherHref =
                      currentMaamar !== null
                        ? actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
                            seg: otherCit.seg_index,
                            footnote: String(targetIdx + 1),
                          }) ?? ""
                        : "";
                    return { id, otherRef, otherHref };
                  })
                  .filter((item): item is NonNullable<typeof item> => item !== null)
              : [];

          const isChildOverlap = (id: string): boolean => {
            if ((c.chain_children ?? []).some((ch) => ch.citation_id === id)) return true;
            const target = allCitations.find((item) => item.citation_id === id);
            return (target?.cited_via ?? []).some((v) => v.citation_id === c.citation_id);
          };

          return (
            <div className={styles["overlapBar"] ?? ""} dir={dir}>
              {showVia && (
                <span>
                  {dict.citedViaLabel}{" "}
                  {viaHref !== null ? (
                    <a
                      className={styles["overlapLink"] ?? ""}
                      href={viaHref}
                      onClick={(e) => {
                        if (isPlainLeftClick(e) && firstVia?.citation_id !== undefined) {
                          pushNestedFromCard(entry, `cit:${firstVia.citation_id}:0`);
                        }
                      }}
                    >
                      <bdi dir="rtl">{viaLabel}</bdi>
                    </a>
                  ) : (
                    <bdi dir="rtl">{viaLabel}</bdi>
                  )}
                </span>
              )}
              {showChildren && (
                <span>
                  {dict.slipCitesLabel}{" "}
                  {childLinks.map((item, idx) => (
                    <span key={item.key}>
                      {idx > 0 ? " · " : ""}
                      {item.chHref !== null && item.chHref !== "" ? (
                        <a
                          className={styles["overlapLink"] ?? ""}
                          href={item.chHref}
                          onClick={(e) => {
                            if (isPlainLeftClick(e) && item.chId !== undefined && item.chId !== "") {
                              pushNestedFromCard(entry, `cit:${item.chId}:0`);
                            }
                          }}
                        >
                          <bdi dir="rtl">{item.chLabel}</bdi>
                          {item.chSnippet !== "" && (
                            <>
                              {" "}
                              <bdi dir="rtl" className={styles["overlapLinkSnippet"] ?? ""}>
                                “{item.chSnippet}”
                              </bdi>
                            </>
                          )}
                        </a>
                      ) : (
                        <>
                          <bdi dir="rtl">{item.chLabel}</bdi>
                          {item.chSnippet !== "" && (
                            <>
                              {" "}
                              <bdi dir="rtl" className={styles["overlapLinkSnippet"] ?? ""}>
                                “{item.chSnippet}”
                              </bdi>
                            </>
                          )}
                        </>
                      )}
                    </span>
                  ))}
                </span>
              )}
              {!showVia && !showChildren && otherLinks.length > 0 && (
                <span>
                  {otherLinks.every((item) => isChildOverlap(item.id))
                    ? dict.slipCitesLabel
                    : dict.citedViaLabel}{" "}
                  {otherLinks.map((item, idx) => (
                    <span key={item.id}>
                      {idx > 0 ? " · " : ""}
                      {item.otherHref !== "" ? (
                        <a
                          className={styles["overlapLink"] ?? ""}
                          href={item.otherHref}
                          onClick={(e) => {
                            if (isPlainLeftClick(e)) {
                              pushNestedFromCard(entry, `cit:${item.id}:0`);
                            }
                          }}
                        >
                          <bdi dir="rtl">{item.otherRef}</bdi>
                        </a>
                      ) : (
                        <bdi dir="rtl">{item.otherRef}</bdi>
                      )}
                    </span>
                  ))}
                </span>
              )}
              {!showVia && !showChildren && otherLinks.length === 0 && hasOverlap && (
                <span>{dict.slipOverlapLabel(overlapIdx + 1, overlapIds.length)}</span>
              )}
            </div>
          );
        })()}

        <div className={styles["scrollArea"]} data-slip-scroll="1">
          <div className={styles["layerOne"] ?? ""} dir="rtl">
            {earlierCit !== undefined &&
              earlierNoteNum !== undefined &&
              earlierNoteHref !== "" && (
                <div style={{ marginBottom: "0.4rem" }} dir={dir}>
                  <a
                    className="note-to-note-chip"
                    href={earlierNoteHref}
                    data-note-pointer={earlierNoteNum}
                    dir={dir}
                    onClick={(e) => {
                      if (isPlainLeftClick(e)) {
                        pushNestedFromCard(entry, `cit:${earlierCit.citation_id}:0`);
                      }
                    }}
                  >
                    {dict.seeEarlierNoteLink(earlierNoteNum)}
                  </a>
                </div>
              )}
            {c.biur_note_he !== undefined && c.biur_note_he !== "" && (
              <div
                className="shared-standoff-chip"
                data-slip-biur-tier="1"
                style={{ marginBottom: "0.45rem" }}
                dir="rtl"
              >
                <strong>{dict.slipTabBiur}:</strong> {c.biur_note_he}
              </div>
            )}
            {isUnavail ? (
              <div className={styles["unavailableNote"] ?? ""} dir={dir}>
                <div className={styles["unavailableLead"] ?? ""}>{dict.slipUnavailableNote}</div>
                <div>
                  {isEn
                    ? unres?.unavailability_detail_en ?? dict.unavailFallbackDetail
                    : unres?.unavailability_detail_he ?? dict.unavailFallbackDetail}
                </div>
              </div>
            ) : (
              <>
                <div
                  className={`${styles["excerptWrap"] ?? ""}${longExcerpt && !isExcerptExpanded ? ` ${styles["isClamped"] ?? ""}` : ""}`}
                >
                  <HighlightedExcerpt
                    text={rawExcerpt}
                    quoteSpans={activeQuoteSpans}
                    diyukSpan={activeDiyukSpan}
                  />
                </div>
                {c.ellipsis_tail_he !== undefined && c.ellipsis_tail_he.trim() !== "" && (
                  <div
                    className="ellipsis-tail-spotlight"
                    data-ellipsis-tail="1"
                    dir={dir}
                  >
                    <bdi dir={dir}>
                      <strong>
                        {uiLang === "en"
                          ? "Completed Omitted Tail («etc.»):"
                          : "השלמת המשך הלשון («וכו׳»):"}
                      </strong>
                    </bdi>{" "}
                    <span dir="rtl">…{c.ellipsis_tail_he}</span>
                  </div>
                )}
                {longExcerpt && (
                  <button
                    type="button"
                    className={styles["expandBtn"] ?? ""}
                    dir={dir}
                    onClick={() => {
                      patchTabState(entry.key, (prev) => ({
                        ...prev,
                        expanded: !prev.expanded,
                      }));
                    }}
                  >
                    {isExcerptExpanded ? dict.slipShowLess : dict.slipShowMore}
                  </button>
                )}
                {diyukAlignment !== null && (
                  <DiyukWordDiff
                    alignment={diyukAlignment}
                    uiLang={uiLang}
                    {...(c.diyuk_check?.girsa_variant_note_he !== undefined
                      ? { girsaNoteHe: c.diyuk_check.girsa_variant_note_he }
                      : {})}
                    {...(diyukAlignment.girsaClassification !== null
                      ? {
                          girsaVariantKind: diyukAlignment.girsaClassification.kind,
                          girsaProvenance: diyukAlignment.girsaClassification.provenance,
                          girsaReasonHe: diyukAlignment.girsaClassification.reasonHe,
                        }
                      : {})}
                  />
                )}
              </>
            )}
          </div>

          <div className={styles["tabBar"] ?? ""} dir={dir}>
            <div
              className={styles["tabList"] ?? ""}
              role="tablist"
              aria-label={dict.drawerAria}
              tabIndex={-1}
              dir={dir}
              onKeyDown={handleTabListKeyDown}
            >
              {tabs.map((t) => {
                const selected = activeCitTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    className={`${styles["tabBtn"] ?? ""}${selected ? ` ${styles["active"] ?? ""}` : ""}`}
                    onClick={() => {
                      patchTabState(entry.key, (prev) => ({
                        ...prev,
                        citTab: prev.citTab === t.id ? null : t.id,
                      }));
                    }}
                  >
                    {t.icon}
                    <span>{t.label}</span>
                  </button>
                );
              })}
            </div>
            {isTopCard && (
              <button
                type="button"
                className={styles["reportBtn"] ?? ""}
                data-report-drawer="citation"
                onClick={() => actions.openMistakeReportFromDrawer?.()}
              >
                <FlagIcon size={13} />
                {dict.reportMistakeItemBtn}
              </button>
            )}
          </div>

          {activeCitTab !== null && (
            <div className={styles["layerTwo"] ?? ""} dir={dir} role="tabpanel">
              {activeCitTab === "witnesses" && (
                <>
                  {mergedAdditionalWitnesses.map((w, idx) => {
                    const wRefUi = formatRefUi(w.sefaria_ref, w.display_ref_he);
                    const relKey = w.relation_to_primary ?? "";
                    const relLbl =
                      relKey !== "" && relKey in dict.motifRelations
                        ? dict.motifRelations[relKey as keyof typeof dict.motifRelations]
                        : relKey;
                    const wUrl = normalizeExternalUrl(w.source_url ?? w.sefaria_url);
                    const wExcerpt = w.canonical_excerpt_he;
                    return (
                      <div key={`${wRefUi}-${String(idx)}`} className={styles["row"] ?? ""}>
                        <div className={styles["rowHead"] ?? ""}>
                          <span className={styles["rowRef"] ?? ""} dir="rtl">
                            {wRefUi}
                          </span>
                          <span className={styles["rowMeta"] ?? ""}>
                            {[
                              w.era_year !== undefined && w.era_year !== 0 ? String(w.era_year) : "",
                              relLbl,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        </div>
                        {w.note_he !== undefined && w.note_he !== "" && (
                          <div className={styles["rowNote"] ?? ""} dir="rtl">
                            {w.note_he}
                          </div>
                        )}
                        {wExcerpt !== "" && (
                          <details className={styles["detailsBlock"] ?? ""}>
                            <summary>{dict.showExcerptLabel}</summary>
                            <div className={styles["detailsExcerpt"] ?? ""} dir="rtl">
                              <HighlightedExcerpt text={wExcerpt} quoteSpans={w.quote_spans} />
                            </div>
                          </details>
                        )}
                        {wUrl !== "" && (
                          <div>
                            <a
                              className={styles["rowLink"] ?? ""}
                              href={wUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              {openExternalSourceLabelUi(uiLang, w.source_provider, wUrl, false)}{" "}
                              <ExternalLinkIcon size={12} />
                            </a>
                          </div>
                        )}
                      </div>
                    );
                  })}
                  {(c.quoted_in_witnesses ?? []).map((qw, idx) => (
                    <div key={`${qw.sefaria_ref}-${String(idx)}`} className={styles["row"] ?? ""}>
                      <div className={styles["rowRef"] ?? ""} dir="rtl">
                        <MasterNameButton text={qw.display_he} uiLang={uiLang} dir="rtl" />
                      </div>
                      {qw.relationship_note_he !== "" && (
                        <div className={styles["rowNote"] ?? ""} dir="rtl">
                          {qw.relationship_note_he}
                        </div>
                      )}
                    </div>
                  ))}
                </>
              )}

              {activeCitTab === "expounders" && expoundersV2 !== null && (
                <>
                  <div className="expounders-toolbar" dir={dir}>
                    <div style={{ display: "inline-flex", gap: "5px", flexWrap: "wrap" }}>
                      {expoundersV2.stanceCounts.agrees > 0 && (
                        <span className="stance-chip is-agrees">
                          {dict.stanceAgrees} ({expoundersV2.stanceCounts.agrees})
                        </span>
                      )}
                      {expoundersV2.stanceCounts.expands > 0 && (
                        <span className="stance-chip is-expands">
                          {dict.stanceExpands} ({expoundersV2.stanceCounts.expands})
                        </span>
                      )}
                      {expoundersV2.stanceCounts.disagrees > 0 && (
                        <span className="stance-chip is-disagrees">
                          {dict.stanceDisagrees} ({expoundersV2.stanceCounts.disagrees})
                        </span>
                      )}
                    </div>
                    {expoundersV2.items.length > 0 && (
                      <button
                        type="button"
                        className={`subtle-btn${cardTabs.disputationMode ? " active" : ""}`}
                        style={{
                          fontSize: "0.74rem",
                          padding: "3px 8px",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: "4px",
                        }}
                        aria-pressed={cardTabs.disputationMode}
                        data-toggle-expounder-disputation="1"
                        onClick={() => {
                          patchTabState(entry.key, (prev) => ({
                            ...prev,
                            disputationMode: !prev.disputationMode,
                          }));
                        }}
                      >
                        <DisputationIcon size={13} />
                        <span>
                          {cardTabs.disputationMode
                            ? dict.disputationListBtn
                            : dict.disputationToggleBtn}
                        </span>
                      </button>
                    )}
                  </div>

                  {cardTabs.disputationMode ? (
                    (expounderDisputations.length > 0
                      ? expounderDisputations.map((dp) => ({
                          ...dp,
                          contrastHeadingHe: dict.disputationContrastHeading,
                          contrastHeadingEn: dict.disputationContrastHeading,
                        }))
                      : expoundersV2.items.slice(0, 3).map((exp, idx) => ({
                          id: `disp-fallback-${String(idx)}`,
                          disputedPhraseHe: exp.disputedPhraseHe ?? quoteExactHe,
                          contrastHeadingHe:
                            exp.stance === "disagrees"
                              ? dict.disputationContrastHeading
                              : exp.stanceMeta.labelHe,
                          contrastHeadingEn:
                            exp.stance === "disagrees"
                              ? dict.disputationContrastHeading
                              : exp.stanceMeta.labelEn,
                          shemMiShmuelView: {
                            titleHe: currentMaamar?.title.header_he ?? dict.disputationSmHeading,
                            summaryHe: c.biur_note_he ?? "",
                            excerptHe: quoteDisplayHe || truncateAtWordBoundary(rawExcerpt, 220),
                          },
                          contrastingView: {
                            workTitleHe: exp.displayHe,
                            supercommentaryTagHe: exp.supercommentary?.tagHe,
                            summaryHe: exp.stanceNoteHe ?? exp.oneLineNoteHe,
                            excerptHe: exp.excerptHe,
                            externalUrl: exp.sefariaUrl,
                          },
                        }))
                    ).map((dp) => (
                      <DisputationCompareView
                        key={dp.id}
                        uiLang={uiLang}
                        compact
                        shemMiShmuelSide={{
                          headingHe: dict.disputationSmHeading,
                          headingEn: dict.disputationSmHeading,
                          sourceLabelHe: dp.shemMiShmuelView.titleHe,
                          excerptHe: dp.shemMiShmuelView.excerptHe,
                          ...(dp.shemMiShmuelView.summaryHe !== ""
                            ? { summaryHe: dp.shemMiShmuelView.summaryHe }
                            : {}),
                        }}
                        contrastingSide={{
                          headingHe: dp.contrastHeadingHe,
                          headingEn: dp.contrastHeadingEn,
                          sourceLabelHe: dp.contrastingView.workTitleHe,
                          excerptHe: dp.contrastingView.excerptHe,
                          ...(dp.contrastingView.summaryHe !== ""
                            ? { summaryHe: dp.contrastingView.summaryHe }
                            : {}),
                          ...(dp.contrastingView.supercommentaryTagHe !== undefined
                            ? { supercommentaryTagHe: dp.contrastingView.supercommentaryTagHe }
                            : {}),
                          ...(dp.contrastingView.externalUrl !== undefined
                            ? { externalUrl: dp.contrastingView.externalUrl }
                            : {}),
                        }}
                        {...(dp.disputedPhraseHe !== undefined && dp.disputedPhraseHe !== ""
                          ? { disputedPhraseHe: dp.disputedPhraseHe }
                          : {})}
                      />
                    ))
                  ) : (
                    expoundersV2.items.map((exp, idx) => {
                      const eUrl = safeHttpUrl(exp.sefariaUrl);
                      const badge =
                        exp.relationshipTier === "primary_expounder"
                          ? dict.expounderPrimaryBadge
                          : dict.expounderParallelBadge;
                      const stanceLbl =
                        uiLang === "en" ? exp.stanceMeta.labelEn : exp.stanceMeta.labelHe;
                      return (
                        <div
                          key={`${exp.sefariaRef}-${String(idx)}`}
                          className={styles["row"] ?? ""}
                          data-expounder-stance={exp.stance}
                        >
                          <div className={styles["rowHead"] ?? ""}>
                            <div style={{ display: "inline-flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
                              <span className={styles["rowRef"] ?? ""} dir="rtl">
                                <MasterNameButton text={exp.displayHe} uiLang={uiLang} dir="rtl" />
                              </span>
                              <span
                                className={`stance-chip is-${exp.stance}`}
                                data-stance-chip={exp.stance}
                                dir={dir}
                              >
                                {stanceLbl}
                              </span>
                              {exp.supercommentary !== null && (
                                <span
                                  className="supercommentary-chip"
                                  data-supercommentary-tag={exp.supercommentary.tagHe}
                                  dir="rtl"
                                >
                                  {exp.supercommentary.tagHe}
                                </span>
                              )}
                            </div>
                            <span className={styles["rowMeta"] ?? ""}>
                              {[badge, exp.angleLabelHe].filter(Boolean).join(" · ")}
                            </span>
                          </div>
                          {(exp.stanceNoteHe ?? exp.oneLineNoteHe) !== "" && (
                            <div className={styles["rowNote"] ?? ""} dir="rtl">
                              {exp.stanceNoteHe ?? exp.oneLineNoteHe}
                            </div>
                          )}
                          {exp.excerptHe !== "" && (
                            <details className={styles["detailsBlock"] ?? ""}>
                              <summary>{dict.showExcerptLabel}</summary>
                              <div className={styles["detailsExcerpt"] ?? ""} dir="rtl">
                                {exp.excerptHe}
                              </div>
                            </details>
                          )}
                          {eUrl !== "" && (
                            <div>
                              <a
                                className={styles["rowLink"] ?? ""}
                                href={eUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                {openExternalSourceLabelUi(uiLang, undefined, eUrl, false)}{" "}
                                <ExternalLinkIcon size={12} />
                              </a>
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}
                </>
              )}

              {activeCitTab === "parallels" &&
                groupParallelsByStance(relatedParallels, uiLang).map((group) => (
                  <div
                    key={group.stance}
                    className="slip-stance-group"
                    data-slip-stance-group={group.stance}
                  >
                    <div className={`slip-stance-heading tone-${group.tone}`} dir={dir}>
                      {group.label} ({String(group.items.length)})
                    </div>
                    {group.items.map((p) => {
                      const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
                      const slbl = streamLabelUi(uiLang, p.target_work);
                      const isBio = p.target_work.reliability === "biographical_tradition";
                      const href =
                        currentMaamar !== null
                          ? actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
                              seg: p.seg_index,
                              parallel: p.parallel_id,
                            }) ?? "#"
                          : "#";
                      const noteTxt = formatBiographicalBracket(
                        p.one_line_note_he ?? p.guiding_question_he ?? "",
                        isBio,
                      );
                      return (
                        <div key={p.parallel_id} className={styles["row"] ?? ""}>
                          <div className={styles["rowHead"] ?? ""}>
                            <a
                              className={styles["rowLink"] ?? ""}
                              href={href}
                              dir="rtl"
                              onClick={(e) => {
                                if (isPlainLeftClick(e)) {
                                  pushNestedFromCard(entry, `par:${p.parallel_id}`);
                                }
                              }}
                            >
                              {pRefUi}
                            </a>
                            <span className={styles["rowMeta"] ?? ""}>{slbl}</span>
                          </div>
                          {noteTxt !== "" && (
                            <div className={styles["rowNote"] ?? ""} dir="rtl">
                              {noteTxt}
                            </div>
                          )}
                          {(p.also_in_anthology?.length ?? 0) > 0 && (
                            <div className="anthology-collapse-note" dir={dir}>
                              <bdi dir={dir}>{uiLang === "en" ? "Also cited in:" : "נדפס גם ב:"}</bdi>{" "}
                              <span dir="rtl">{(p.also_in_anthology ?? []).join(" · ")}</span>
                            </div>
                          )}
                          {(p.target_excerpt_he ?? "").trim() !== "" && (
                            <details
                              className={styles["detailsBlock"] ?? ""}
                              onToggle={recomputePosition}
                            >
                              <summary>{dict.showExcerptLabel}</summary>
                              <div className={styles["detailsExcerpt"] ?? ""} dir="rtl">
                                {formatBiographicalBracket(p.target_excerpt_he ?? "", isBio)}
                              </div>
                            </details>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ))}

              {activeCitTab === "insefer" && (
                <>
                  {otherAppearances.map((a, idx) => {
                    const te = tocById[a.maamar_id];
                    const secLbl = te
                      ? sectionTitleUi(uiLang, te.section_id ?? "", a.section_title_he ?? "")
                      : a.section_title_he ?? "";
                    const yrLbl = yearDisplayUi(uiLang, a.year_he ?? "", te?.year_numeric);
                    const href =
                      actions.buildMaamarUrl?.(a.maamar_id, { seg: a.seg_index }) ??
                      `/maamar/${encodeURIComponent(a.maamar_id)}/${String(a.seg_index)}`;
                    return (
                      <InSeferSnippetRow
                        key={`${a.maamar_id}-${String(a.seg_index)}-${String(idx)}`}
                        maamarId={a.maamar_id}
                        segIndex={a.seg_index}
                        headerHe={a.maamar_header_he ?? ""}
                        metaText={[secLbl, yrLbl, a.angle_label_he ?? ""].filter(Boolean).join(" · ")}
                        href={href}
                        refId={a.ref_id}
                        {...(c.sefaria_ref !== undefined ? { sefariaRef: c.sefaria_ref } : {})}
                        onToggle={recomputePosition}
                      />
                    );
                  })}
                  {motifCrossOccs.map((occ, idx) => {
                    const te = tocById[occ.maamar_id];
                    const secLbl = te
                      ? sectionTitleUi(uiLang, te.section_id ?? "", occ.section_title_he)
                      : occ.section_title_he;
                    const yrLbl = yearDisplayUi(
                      uiLang,
                      occ.year_he,
                      occ.year_numeric ?? te?.year_numeric,
                    );
                    const href =
                      actions.buildMaamarUrl?.(occ.maamar_id, {
                        seg: occ.seg_index,
                        footnote: occ.citation_id ?? null,
                      }) ?? `/maamar/${encodeURIComponent(occ.maamar_id)}/${String(occ.seg_index)}`;
                    return (
                      <InSeferSnippetRow
                        key={`${occ.maamar_id}-${String(occ.seg_index)}-m-${String(idx)}`}
                        maamarId={occ.maamar_id}
                        segIndex={occ.seg_index}
                        headerHe={occ.maamar_header_he}
                        metaText={[secLbl, yrLbl].filter(Boolean).join(" · ")}
                        href={href}
                        {...(occ.citation_id !== undefined ? { refId: occ.citation_id } : {})}
                        {...(occ.cue_he !== undefined ? { cueHe: occ.cue_he } : {})}
                        {...(occ.anchor_exact_he !== undefined
                          ? { fallbackAnchorText: occ.anchor_exact_he }
                          : {})}
                        onToggle={recomputePosition}
                      />
                    );
                  })}
                </>
              )}

              {activeCitTab === "search" && (
                <>
                  {unres !== null && (
                    <div className={styles["row"] ?? ""}>
                      {unres.work_title_he !== undefined && unres.work_title_he !== "" && (
                        <div className={styles["rowNote"] ?? ""} dir="rtl">
                          <span className={styles["groupLabel"] ?? ""}>{dict.unavailMetaWork} </span>
                          <span>{unres.work_title_he}</span>
                        </div>
                      )}
                      {unres.unresolved_id !== "" && (
                        <div className={styles["rowNote"] ?? ""}>
                          <span className={styles["groupLabel"] ?? ""}>
                            {dict.unavailMetaCatalogId}{" "}
                          </span>
                          <code dir="ltr">{unres.unresolved_id}</code>
                        </div>
                      )}
                      {(unres.checked_providers?.length ?? 0) > 0 && (
                        <div className={styles["rowNote"] ?? ""}>
                          <span className={styles["groupLabel"] ?? ""}>
                            {dict.unavailProvidersLabel}{" "}
                          </span>
                          <span>
                            {(unres.checked_providers ?? [])
                              .map((cp) => providerLabelUi(uiLang, cp.provider))
                              .join(" · ")}
                          </span>
                        </div>
                      )}
                    </div>
                  )}
                  {searchLinks.length > 0 && (
                    <div className={styles["row"] ?? ""}>
                      <div className={styles["groupLabel"] ?? ""}>{dict.unavailSearchLabel}</div>
                      <div className={styles["searchLinks"] ?? ""}>
                        {searchLinks.map((sl) => {
                          const sUrl = safeHttpUrl(sl.url);
                          if (sUrl === "") return null;
                          const lbl = isEn
                            ? sl.label_en || sl.label_he
                            : sl.label_he || sl.label_en;
                          return (
                            <a
                              key={`${sl.provider}-${sUrl}`}
                              className={styles["rowLink"] ?? ""}
                              href={sUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              {lbl} <ExternalLinkIcon size={12} />
                            </a>
                          );
                        })}
                      </div>
                    </div>
                  )}
                  {leads.length > 0 && (
                    <div className={styles["row"] ?? ""}>
                      <details className={styles["detailsBlock"] ?? ""}>
                        <summary>{dict.unavailLeadsToggle(leads.length)}</summary>
                        <div style={{ marginTop: "6px" }}>
                          {leads.map((ld, idx) => {
                            const lUrl = safeHttpUrl(ld.url);
                            const pct = Math.round((ld.overlap ?? 0) * 100);
                            const leadRef = ld.ref ?? ld.ref_he ?? "";
                            return (
                              <div key={`${leadRef}-${String(idx)}`} style={{ marginBottom: "6px" }}>
                                <span className={styles["rowMeta"] ?? ""}>
                                  {providerLabelUi(uiLang, ld.provider)} · {String(pct)}%{" "}
                                </span>
                                {lUrl !== "" ? (
                                  <a
                                    className={styles["rowLink"] ?? ""}
                                    href={lUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                  >
                                    {leadRef}
                                  </a>
                                ) : (
                                  <span>{leadRef}</span>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </details>
                    </div>
                  )}
                </>
              )}

              {activeCitTab === "verify" && (
                <>
                  <div className={styles["verifyStatusLine"] ?? ""}>
                    <VerificationSeal status={sealStatus} size={14} />
                    <span>
                      {sealStatus === "unavailable"
                        ? dict.slipUnavailableNote
                        : sealStatus === "unconfirmed"
                          ? dict.slipUnconfirmedNote
                          : c.verification?.method === "deterministic_ngram"
                            ? dict.slipVerifiedDeterministic(overlapPct)
                            : dict.slipVerifiedBlind}
                    </span>
                  </div>

                  {c.source_anchor?.exact_text !== undefined &&
                    c.source_anchor.exact_text !== "" && (
                      <div className={styles["row"] ?? ""}>
                        <span className={styles["groupLabel"] ?? ""}>
                          {dict.quoteInSmLabel(intToGematria(c.seg_index))}{" "}
                        </span>
                        <span dir="rtl">{c.source_anchor.exact_text}</span>
                      </div>
                    )}

                  {c.attribution_note_he !== undefined && c.attribution_note_he !== "" && (
                    <div className={styles["row"] ?? ""}>
                      <span className={styles["groupLabel"] ?? ""}>
                        {dict.identifiedSourcePrefix}
                      </span>
                      <span dir="rtl">{c.attribution_note_he}</span>
                    </div>
                  )}

                  {c.diyuk_check?.has_verbal_diyuk === true && (
                    <div className={styles["row"] ?? ""}>
                      <span dir="rtl">
                        {dict.verbalDiyukBadge(c.diyuk_check.diyuk_phrase_he ?? "")}
                      </span>
                    </div>
                  )}

                  {c.diyuk_check?.girsa_variant_note_he !== undefined &&
                    c.diyuk_check.girsa_variant_note_he !== "" && (
                      <div className={styles["row"] ?? ""}>
                        <span className={styles["groupLabel"] ?? ""}>
                          {dict.girsaBannerPrefix}
                        </span>
                        <span dir="rtl">{c.diyuk_check.girsa_variant_note_he}</span>
                      </div>
                    )}

                  {(c.chain_children?.length ?? 0) > 0 && (
                    <div className={styles["row"] ?? ""}>
                      <ChainChips
                        citation={{ ...c, cited_via: [] }}
                        uiLang={uiLang}
                        interactive
                        onNavigateNode={handleChainNavigate}
                      />
                    </div>
                  )}

                  <SourceLicenseBar item={c} uiLang={uiLang} compact />

                  {audit?.blind_agent_evaluation?.independent_target_claim_he !== undefined &&
                    audit.blind_agent_evaluation.independent_target_claim_he !== "" && (
                      <div className={styles["row"] ?? ""}>
                        <span className={styles["groupLabel"] ?? ""}>
                          {dict.auditIndepSummary}
                        </span>
                        <span dir="rtl">
                          {audit.blind_agent_evaluation.independent_target_claim_he}
                        </span>
                      </div>
                    )}

                  {auditId !== "" && actions.buildAuditUrl !== undefined && (
                    <div className={styles["verifyActions"] ?? ""}>
                      <a
                        className={styles["rowLink"] ?? ""}
                        href={actions.buildAuditUrl(auditId)}
                      >
                        {dict.slipFullAuditLink}
                      </a>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>

        {isTopCard && (
          <div className={styles["navFooter"] ?? ""} dir={dir}>
            <button
              type="button"
              className={styles["navBtn"] ?? ""}
              title={dict.prevCitTitle}
              aria-label={dict.prevCitTitle}
              onClick={() => actions.stepCitationInDrawer?.(-1)}
            >
              <ChevronStartIcon size={14} />
              <span>{dict.slipPrevBtn}</span>
            </button>
            {currentCitIdx >= 0 && allCitations.length > 0 && (
              <span className={styles["navCounter"] ?? ""}>
                {dict.slipCitCounter(currentCitIdx + 1, allCitations.length)}
              </span>
            )}
            <button
              type="button"
              className={styles["navBtn"] ?? ""}
              title={dict.nextCitTitle}
              aria-label={dict.nextCitTitle}
              onClick={() => actions.stepCitationInDrawer?.(1)}
            >
              <span>{dict.slipNextBtn}</span>
              <ChevronEndIcon size={14} />
            </button>
          </div>
        )}
      </>
    );
  };

  const renderParallelCardBody = (
    entry: Extract<SlipEntry, { readonly kind: "par" }>,
    isTopCard: boolean,
    titleId: string,
  ): ReactNode => {
    const p = entry.par;
    const activeParTab = getTabState(entry.key).parTab;
    const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
    const dialogTitle = dict.drawerParTitle(seferTitleUi(p.target_work.sefer_he));
    const seferUi = seferTitleUi(p.target_work.sefer_he);
    const authorUi = authorNameUi(uiLang, p.target_work.author_he ?? "");
    const streamLbl = streamLabelUi(uiLang, p.target_work);
    const extHref = normalizeExternalUrl(p.sefaria_url ?? p.source_url);
    const targetMid =
      p.target_maamar_id !== undefined &&
      p.target_maamar_id !== "" &&
      tocById[p.target_maamar_id] !== undefined
        ? p.target_maamar_id
        : null;
    const internalHref =
      targetMid !== null
        ? actions.buildMaamarUrl?.(targetMid) ?? `/maamar/${encodeURIComponent(targetMid)}`
        : "";
    const auditId = p.verification?.audit_id ?? "";
    const auditHref =
      auditId !== "" && actions.buildAuditUrl !== undefined ? actions.buildAuditUrl(auditId) : "";
    const blindTotal = p.verification?.blind_scores?.total;

    const closeBtnTitle = isTopCard && hasContext ? dict.slipCloseNestedLabel : dict.closeAria;
    const handleCloseClick = (): void => {
      if (isTopCard && hasContext) {
        popTopNested();
      } else {
        closeAllSlips();
      }
    };

    return (
      <>
        <div className={styles["header"] ?? ""} data-slip-header="1" dir={dir}>
          <div className={styles["sourceLead"] ?? ""}>
            <h3 id={titleId} className={styles["title"] ?? ""} dir="rtl">
              <VerificationSeal status="blind" size={14} />
              <span className="sr-only">{dialogTitle}</span>
              <span aria-hidden="true">{pRefUi}</span>
            </h3>
            <span className={styles["subMeta"] ?? ""}>
              {streamLbl !== "" && <span>{streamLbl}</span>}
              {streamLbl !== "" && authorUi !== "" && " · "}
              {authorUi !== "" && (
                <MasterNameButton
                  text={authorUi}
                  matchText={p.target_work.author_he ?? ""}
                  uiLang={uiLang}
                  dir={dir}
                />
              )}
            </span>
          </div>
          <div className={styles["headerActions"] ?? ""}>
            {currentMaamarId !== null && (() => {
              const parPaneId = `par:${p.parallel_id}`;
              const isParPinnedDesk = pinnedPanes.some((pane) => pane.id === parPaneId);
              return (
                <button
                  type="button"
                  className={`${styles["headerBtn"] ?? ""}${isParPinnedDesk ? ` ${styles["headerBtnActive"] ?? ""}` : ""}`}
                  data-pin-desk="1"
                  aria-pressed={isParPinnedDesk}
                  title={dict.pinToStudyDeskBtn}
                  aria-label={dict.pinToStudyDeskBtn}
                  onClick={() => {
                    if (isParPinnedDesk) {
                      actions.unpinStudyPane?.(parPaneId);
                      return;
                    }
                    actions.pinStudyPane?.(
                      {
                        id: parPaneId,
                        kind: "parallel",
                        maamarId: currentMaamarId,
                        segIndex: p.seg_index,
                        titleHe: pRefUi,
                        subMetaHe: [streamLbl, authorUi].filter(Boolean).join(" · "),
                        excerptHe: (p.target_excerpt_he ?? "").slice(0, 650),
                        ...(p.footnote_he !== undefined && p.footnote_he !== ""
                          ? { noteHe: p.footnote_he }
                          : {}),
                        ...(extHref !== "" ? { externalUrl: extHref } : {}),
                        ...(internalHref !== "" ? { internalHref } : {}),
                        collapsed: false,
                      },
                      "desk",
                    );
                  }}
                >
                  <StudyDeskIcon size={14} />
                </button>
              );
            })()}
            {extHref !== "" && (
              <a
                className={styles["headerBtn"] ?? ""}
                href={extHref}
                target="_blank"
                rel="noopener noreferrer"
                title={dict.openSeferInSefaria(seferUi).replace(/\s*↗$/, "")}
                aria-label={dict.openSeferInSefaria(seferUi).replace(/\s*↗$/, "")}
              >
                <span>{dict.slipOpenSefariaShort}</span>
                <ExternalLinkIcon size={14} />
              </a>
            )}
            <button
              type="button"
              className={styles["headerBtn"] ?? ""}
              title={closeBtnTitle}
              aria-label={closeBtnTitle}
              onClick={handleCloseClick}
            >
              <CloseIcon size={15} />
            </button>
          </div>
        </div>

        <div className={styles["scrollArea"]} data-slip-scroll="1">
          <div className={styles["layerOne"] ?? ""} dir="rtl">
            {p.guiding_question_he !== undefined && p.guiding_question_he !== "" && (
              <div className={styles["guidingQuestion"] ?? ""}>{p.guiding_question_he}</div>
            )}
            <div className={styles["excerptWrap"] ?? ""}>{p.target_excerpt_he ?? ""}</div>
            {internalHref !== "" && (
              <div className={styles["primaryLinkRow"] ?? ""} dir={dir}>
                <a className={styles["inlineActionLink"] ?? ""} href={internalHref}>
                  {dict.openInternalMaamar.replace(/\s*[←→]$/, "")}
                </a>
              </div>
            )}
          </div>

          <div className={styles["tabBar"] ?? ""} dir={dir}>
            <div
              className={styles["tabList"] ?? ""}
              role="tablist"
              aria-label={dict.drawerAria}
              tabIndex={-1}
              dir={dir}
              onKeyDown={handleTabListKeyDown}
            >
              {(
                [
                  ["biur", dict.slipTabBiur, <ExpoundersIcon key="i-biur" size={12} />],
                  ["verify", dict.slipTabVerification, <VerifyShieldIcon key="i-verify" size={12} />],
                ] as const
              ).map(([id, label, icon]) => {
                const selected = activeParTab === id;
                return (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    className={`${styles["tabBtn"] ?? ""}${selected ? ` ${styles["active"] ?? ""}` : ""}`}
                    onClick={() => {
                      patchTabState(entry.key, (prev) => ({
                        ...prev,
                        parTab: prev.parTab === id ? null : id,
                      }));
                    }}
                  >
                    {icon}
                    <span>{label}</span>
                  </button>
                );
              })}
            </div>
            {isTopCard && (
              <button
                type="button"
                className={styles["reportBtn"] ?? ""}
                data-report-drawer="parallel"
                onClick={() => actions.openMistakeReportFromDrawer?.()}
              >
                <FlagIcon size={13} />
                {dict.reportMistakeItemBtn}
              </button>
            )}
          </div>

          {activeParTab !== null && (
            <div className={styles["layerTwo"] ?? ""} dir={dir} role="tabpanel">
              {activeParTab === "biur" && (
                <div className={styles["rowNote"] ?? ""} dir="rtl">
                  <strong>{p.dibur_hamatchil_he ?? ""}</strong>
                  {p.dibur_hamatchil_he ? " — " : ""}
                  {p.footnote_he ?? ""}
                </div>
              )}
              {activeParTab === "verify" && (
                <>
                  <div className={styles["verifyStatusLine"] ?? ""}>
                    <VerificationSeal status="blind" size={14} />
                    <span>
                      {blindTotal !== undefined
                        ? `${dict.slipVerifiedBlind} (${String(blindTotal)}/10)`
                        : dict.slipVerifiedBlind}
                    </span>
                  </div>
                  {(p.shared_anchors?.length ?? 0) > 0 && (
                    <div className={styles["row"] ?? ""}>
                      <span className={styles["groupLabel"] ?? ""}>
                        {dict.sharedAnchorsPrefix}
                      </span>
                      <span>{(p.shared_anchors ?? []).join(" · ")}</span>
                    </div>
                  )}
                  <SourceLicenseBar item={p} uiLang={uiLang} compact />
                  {auditHref !== "" && (
                    <div className={styles["verifyActions"] ?? ""}>
                      <a className={styles["rowLink"] ?? ""} href={auditHref} data-par-audit={auditId}>
                        {dict.slipFullAuditLink}
                      </a>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      </>
    );
  };

  const renderSelfRefCardBody = (
    entry: Extract<SlipEntry, { readonly kind: "sr" }>,
    isTopCard: boolean,
    titleId: string,
  ): ReactNode => {
    const sRef = entry.sr;
    const activeSrTab = getTabState(entry.key).srTab;
    const dialogTitle = dict.selfRefDrawerTitle(sRef.display_ref_he ?? sRef.target_unit_ref ?? "");
    const resolvedTarget = srCachedTarget ?? srQueriedTarget;
    const targetSegIdx =
      sRef.target_seg_index !== undefined && sRef.target_seg_index > 0
        ? sRef.target_seg_index
        : 1;
    const targetSegG = intToGematria(targetSegIdx);
    const internalHref =
      srTargetMid !== null
        ? actions.buildMaamarUrl?.(srTargetMid, { seg: targetSegIdx }) ??
          `/maamar/${encodeURIComponent(srTargetMid)}/${String(targetSegIdx)}`
        : "";
    const summaryText =
      resolvedTarget?.mavo?.summary_he ?? srTargetToc?.one_line_summary_he ?? "";
    const targetSegStep =
      resolvedTarget?.segments.find((s) => s.seg_index === targetSegIdx)?.step_he ?? "";
    const extUrl = normalizeExternalUrl(sRef.sefaria_url);
    const shared = sRef.shared_source_refs ?? [];

    const closeBtnTitle = isTopCard && hasContext ? dict.slipCloseNestedLabel : dict.closeAria;
    const handleCloseClick = (): void => {
      if (isTopCard && hasContext) {
        popTopNested();
      } else {
        closeAllSlips();
      }
    };

    return (
      <>
        <div className={styles["header"] ?? ""} data-slip-header="1" dir={dir}>
          <div className={styles["sourceLead"] ?? ""}>
            <h3 id={titleId} className={styles["title"] ?? ""} dir="rtl">
              <VerificationSeal status="blind" size={14} />
              <span className="sr-only">{dialogTitle}</span>
              <span aria-hidden="true">
                {srTargetToc?.header_he ?? sRef.display_ref_he ?? ""}
              </span>
            </h3>
            {srTargetToc !== undefined && (
              <span className={styles["subMeta"] ?? ""} dir="rtl">
                {[srTargetToc.section_title_he, formatHebrewYearDisplay(srTargetToc.year_he)].filter(Boolean).join(" · ")}
              </span>
            )}
          </div>
          <div className={styles["headerActions"] ?? ""}>
            {extUrl !== "" && (
              <a
                className={styles["headerBtn"] ?? ""}
                href={extUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={dict.selfRefOpenSefaria.replace(/\s*↗$/, "")}
                aria-label={dict.selfRefOpenSefaria.replace(/\s*↗$/, "")}
              >
                <span>{dict.slipOpenSefariaShort}</span>
                <ExternalLinkIcon size={14} />
              </a>
            )}
            <button
              type="button"
              className={styles["headerBtn"] ?? ""}
              title={closeBtnTitle}
              aria-label={closeBtnTitle}
              onClick={handleCloseClick}
            >
              <CloseIcon size={15} />
            </button>
          </div>
        </div>

        <div className={styles["scrollArea"]} data-slip-scroll="1">
          <div className={styles["layerOne"] ?? ""} dir="rtl">
            <div className={styles["excerptWrap"] ?? ""}>
              {summaryText !== "" ? summaryText : sRef.target_excerpt_he ?? ""}
            </div>
            {internalHref !== "" && (
              <div className={styles["primaryLinkRow"] ?? ""} dir={dir}>
                <a className={styles["inlineActionLink"] ?? ""} href={internalHref}>
                  {dict.selfRefOpenParagraph(targetSegG, targetSegIdx)}
                </a>
              </div>
            )}
          </div>

          <div className={styles["tabBar"] ?? ""} dir={dir}>
            <div
              className={styles["tabList"] ?? ""}
              role="tablist"
              aria-label={dict.drawerAria}
              dir={dir}
            >
              <button
                type="button"
                role="tab"
                aria-selected={activeSrTab === "context"}
                className={`${styles["tabBtn"] ?? ""}${activeSrTab === "context" ? ` ${styles["active"] ?? ""}` : ""}`}
                onClick={() => {
                  patchTabState(entry.key, (prev) => ({
                    ...prev,
                    srTab: prev.srTab === "context" ? null : "context",
                  }));
                }}
              >
                <WitnessesIcon size={12} />
                <span>{dict.slipTabContext}</span>
              </button>
            </div>
            {isTopCard && (
              <button
                type="button"
                className={styles["reportBtn"] ?? ""}
                data-report-drawer="selfref"
                onClick={() => actions.openMistakeReportFromDrawer?.()}
              >
                <FlagIcon size={13} />
                {dict.reportMistakeItemBtn}
              </button>
            )}
          </div>

          {activeSrTab === "context" && (
            <div className={styles["layerTwo"] ?? ""} dir={dir} role="tabpanel">
              {targetSegStep !== "" && (
                <div className={styles["row"] ?? ""}>
                  <span className={styles["groupLabel"] ?? ""}>
                    {dict.selfRefTargetParagraphStepLabel(targetSegG, targetSegIdx)}
                  </span>
                  <span className={styles["rowNote"] ?? ""} dir="rtl">
                    {targetSegStep}
                  </span>
                </div>
              )}
              {shared.length > 0 && (
                <div className={styles["row"] ?? ""}>
                  <span className={styles["groupLabel"] ?? ""}>
                    {dict.selfRefSharedSourcesLabel}
                  </span>
                  <span>{shared.join(" · ")}</span>
                </div>
              )}
            </div>
          )}
        </div>
      </>
    );
  };

  const placedAbove = coords?.placedAbove === true;

  return (
    <div id="citation-slip" ref={slipRef} className={stackCls} style={inlineStyle}>
      {displayEntries.map(({ entry, isTop }, idx) => {
        const isLast = idx === displayEntries.length - 1;
        const isUnavail = entry.kind === "cit" && isSourceTextUnavailable(entry.cit);
        const titleId = isTop ? "citation-slip-title" : `citation-slip-ctx-title-${String(idx)}`;
        const cardCls = [
          styles["slip"] ?? "",
          isTop ? (styles["isTopCard"] ?? "") : (styles["isContextCard"] ?? ""),
          isUnavail ? (styles["isUnavailable"] ?? "") : "",
          !placedAbove && idx === 0 ? (styles["hasTickTop"] ?? "") : "",
          placedAbove && isLast ? (styles["hasTickBottom"] ?? "") : "",
        ]
          .filter(Boolean)
          .join(" ");

        const fitToContent = manualHeightKey !== activeKey;
        const cardStyle =
          isTop && !isMobileViewport
            ? resolveSlipCardHeightStyle(customSize?.height, fitToContent)
            : undefined;

        const isDuplicateCitInStack =
          entry.kind === "cit" &&
          displayEntries.some(
            (other, oIdx) =>
              oIdx !== idx &&
              other.entry.kind === "cit" &&
              other.entry.cit.citation_id === entry.cit.citation_id,
          );
        const cardKey =
          entry.kind === "cit" && !isDuplicateCitInStack
            ? `cit:${entry.cit.citation_id}`
            : entry.key;

        const cardTabs = getTabState(entry.key);
        const hasOpenLayerTwo =
          (entry.kind === "cit" && cardTabs.citTab !== null) ||
          (entry.kind === "par" && cardTabs.parTab !== null) ||
          (entry.kind === "sr" && cardTabs.srTab !== null);
        const tickTone =
          placedAbove && isLast
            ? isTop && (!isMobileViewport || entry.kind === "cit")
              ? "paper2"
              : hasOpenLayerTwo
                ? "paper0"
                : "paper1"
            : undefined;

        return (
          <aside
            key={cardKey}
            className={cardCls}
            style={cardStyle}
            role="dialog"
            aria-modal={isMobileViewport && isTop ? "true" : "false"}
            aria-labelledby={titleId}
            data-slip-role={isTop ? "active" : "context"}
            data-tick-tone={tickTone}
          >
            <div className={styles["slipInner"] ?? ""}>
              {isTop && <div className={styles["grabber"] ?? ""} aria-hidden="true" />}
              {entry.kind === "cit"
                ? renderCitationCardBody(entry, isTop, titleId)
                : entry.kind === "par"
                  ? renderParallelCardBody(entry, isTop, titleId)
                  : renderSelfRefCardBody(entry, isTop, titleId)}
              {isTop && !isMobileViewport && (
                <div className={styles["resizeRail"] ?? ""}>
                  <div
                    className={styles["resizeEdgeBottom"] ?? ""}
                    data-slip-resize-y="1"
                    aria-hidden="true"
                    onPointerDown={handleResizeBottomPointerDown}
                    onPointerMove={handleResizePointerMove}
                    onPointerUp={handleResizePointerEnd}
                    onPointerCancel={handleResizePointerEnd}
                    onLostPointerCapture={handleResizePointerEnd}
                    onDoubleClick={handleResizeReset}
                  />
                  <button
                    type="button"
                    className={styles["resizeHandle"] ?? ""}
                    data-slip-resize="1"
                    title={dict.slipResizeHandleLabel}
                    aria-label={dict.slipResizeHandleLabel}
                    onPointerDown={handleResizePointerDown}
                    onPointerMove={handleResizePointerMove}
                    onPointerUp={handleResizePointerEnd}
                    onPointerCancel={handleResizePointerEnd}
                    onLostPointerCapture={handleResizePointerEnd}
                    onDoubleClick={handleResizeReset}
                    onKeyDown={handleResizeKeyDown}
                  />
                </div>
              )}
            </div>
          </aside>
        );
      })}
    </div>
  );
});
