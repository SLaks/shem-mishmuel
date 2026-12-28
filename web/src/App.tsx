import { useEffect, useRef, useState, type ReactNode } from "react";
import { attachBottomSheetSwipe } from "../bottom-sheet.ts";
import { resolveHashedUrl } from "../hashed-fetch.ts";
import { REGISTERED_STATIC_URLS } from "../hashed-url-registry.ts";
import {
  getMistakeCount,
  getMistakes,
  type MistakeCategoryId,
  type MistakeLocation,
} from "../mistake-store.ts";
import {
  parseRevealedParam,
  serializeRevealedSet,
  type ParsedRoute,
  type RouteContext,
  type RouteInput,
} from "../router.ts";
import {
  getAllHighlights,
  getAllNotes,
  getLastRead,
  setLastRead,
  toggleMaamarLearned,
  toggleSegmentBookmark,
  saveSegmentNote,
  addSegmentHighlight,
  removeSegmentHighlight,
  upsertChazarahCards,
} from "../study-store.ts";
import { generateChazarahCardsForMaamar } from "./lib/chazarahAndTable.ts";
import {
  formatRefUi,
  getNumberedCitations,
  inferAuditSectionFromId,
  resolveCitationParam,
} from "../ui-helpers.ts";
import {
  ChevronEndIcon,
  ChevronStartIcon,
  CloseIcon,
  PinBesideIcon,
} from "./components/common/Icons.tsx";
import { DisplayPrefsPopover } from "./components/common/DisplayPrefsPopover.tsx";
import { ErrorBoundary } from "./components/common/ErrorBoundary.tsx";
import { GlobalEntityPopupHost } from "./components/common/GlobalEntityPopupHost.tsx";
import { ToastBanner } from "./components/common/ToastBanner.tsx";
import { SourceDrawerRoot } from "./components/drawer/SourceDrawerRoot.tsx";
import { TopBar } from "./components/layout/TopBar.tsx";
import { ModalRoot } from "./components/modals/ModalRoot.tsx";
import { SeferReader } from "./components/reader/SeferReader.tsx";
import { TocSidebar } from "./components/toc/TocSidebar.tsx";
import { SourcesView } from "./components/views/SourcesView.tsx";
import { ThemesView } from "./components/views/ThemesView.tsx";
import { TopicsView } from "./components/views/TopicsView.tsx";
import {
  fetchAuditShard,
  fetchCollectiveMotifs,
  fetchGraph,
  fetchMaamar,
  fetchManifest,
  fetchSources,
  fetchThemes,
  fetchToc,
  fetchTopics,
  fetchUnresolved,
  getAllDataModuleLoaders,
  hasDataModule,
  loadData,
  prefetchMaamar as prefetchMaamarQuery,
  type AuditShardIndexDoc,
} from "./data/queries.ts";
import { useAppRouter } from "./hooks/useAppRouter.ts";
import { useScrollHeader } from "./hooks/useScrollHeader.ts";
import { getUiDir, getUiStrings, seferTitleUi } from "./i18n/strings.ts";
import {
  decodeChavrusaLayerHash,
  encodeChavrusaLayerHash,
} from "./reader/engineAdapters.ts";
import {
  getActivePopoverMeta,
  getActivePopoverScrollY,
  getSelectionToolbarScrollY,
  hidePreviewPopover,
  hideRtPopover,
  hideSelectionToolbar,
  popNestedSlipIfAny,
  popTransientPopupIfAny,
  showSelectionToolbar,
} from "./reader/popoverStore.ts";
import {
  clearPendingSelection,
  consumeActiveSelection,
  inferCategoryFromContainerType,
  rememberPendingSelection,
  type SelectionCaptureContext,
} from "./reader/selectionCapture.ts";
import { closeAllEntityPopups } from "./state/entityPopupStore.ts";
import {
  bumpMistakeRevision,
  bumpStudyRevision,
  getAppBridgeActions,
  getAppBridgeSnapshot,
  patchAppBridgeSnapshot,
  registerAppBridgeActions,
  useAppSelector,
  type AppBridgeSnapshot,
  type MistakeDraft,
  type PrintOptions,
} from "./state/appBridge.ts";
import type {
  ActiveView,
  AuditEntry,
  Citation,
  CollectiveMotif,
  CollectiveMotifsDocument,
  CompassDirection,
  CompassHistoryEntry,
  Density,
  FontFamily,
  GraphDocument,
  GraphTrailState,
  LineageTriadItem,
  Maamar,
  Manifest,
  MistakeModalTab,
  ModalType,
  Parallel,
  PinnedStudyPane,
  ReadingLensLevel,
  ReturnTrailEntry,
  SelfRef,
  SharedStandoffAnnotation,
  SharedStandoffPack,
  SourceAppearance,
  SourceBook,
  SourceCorpus,
  SourcesDocument,
  StudyHubTab,
  StudyMode,
  Theme,
  ThemeItem,
  ThemesDocument,
  TocAxis,
  TocDocument,
  TocEntry,
  TopicsDocument,
  TopicSubtab,
  UiLang,
  UnresolvedEntry,
  WordLookupTarget,
} from "./types/corpus.ts";
import {
  intToGematria,
  isSourceTextUnavailable,
  stripNikudStr,
} from "./utils/format.ts";

const MOBILE_BREAKPOINT = 980;
const DESKTOP_DOCK_BREAKPOINT = 1280;

const THEME_COLORS: Readonly<Record<Theme, string>> = {
  light: "#F7F4EE",
  sepia: "#F1E7D4",
  dark: "#141312",
};

function readSavedLang(): UiLang {
  try {
    const v = localStorage.getItem("sm_ui_lang");
    return v === "en" || v === "he" ? v : "he";
  } catch {
    return "he";
  }
}

function readSavedBool(key: string, fallback: boolean): boolean {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v === "true";
  } catch {
    return fallback;
  }
}

function readSavedFontScale(): number {
  try {
    const n = parseFloat(localStorage.getItem("sm_font_scale") ?? "");
    return !Number.isNaN(n) && n >= 0.82 && n <= 1.35 ? n : 1.0;
  } catch {
    return 1.0;
  }
}

function readSavedEnum<T extends string>(
  key: string,
  allowed: readonly T[],
  fallback: T,
): T {
  try {
    const v = localStorage.getItem(key);
    return v !== null && (allowed as readonly string[]).includes(v)
      ? (v as T)
      : fallback;
  } catch {
    return fallback;
  }
}

interface ControllerState {
  uiLang: UiLang;
  theme: Theme;
  activeView: ActiveView;
  visitedViews: Record<ActiveView, boolean>;
  tocAxis: TocAxis;
  tocQuery: string;
  studyMode: StudyMode;
  readingLens: ReadingLensLevel;
  showNikud: boolean;
  showPunct: boolean;
  fontScale: number;
  fontFamily: FontFamily;
  density: Density;
  inlineRt: boolean;
  inlineTypos: boolean;
  quietMarkup: boolean;
  showInlineSubheadings: boolean;
  showPivotBold: boolean;
  focusMode: boolean;
  isDrawerDocked: boolean;
  wordLookupMode: boolean;
  wordLookupTarget: WordLookupTarget | null;
  wordLookupScrollY: number | null;
  isCompassOpen: boolean;
  compassTransitionSeq: number;
  compassTransitionDir: CompassDirection;
  compassHistory: CompassHistoryEntry[];
  isBlueprintOpen: boolean;
  graphTrail: GraphTrailState | null;
  pinnedPanes: PinnedStudyPane[];
  inlinePopinSegs: Record<number, readonly PinnedStudyPane[]>;
  sharedLayer: SharedStandoffPack | null;

  manifest: Manifest | null;
  toc: TocDocument | null;
  topics: TopicsDocument | null;
  sources: SourcesDocument | null;
  themes: ThemesDocument | null;
  graph: GraphDocument | null;
  graphLoaded: boolean;
  graphPromise: Promise<void> | null;
  themesLoaded: boolean;
  themesPromise: Promise<void> | null;
  topicsLoaded: boolean;
  topicsPromise: Promise<void> | null;
  sourcesLoaded: boolean;
  sourcesPromise: Promise<void> | null;
  sourceShardsLoaded: Set<string>;
  sourceShardPromises: Map<string, Promise<void>>;
  collectiveMotifs: CollectiveMotifsDocument | null;
  collectiveMotifsById: Record<string, CollectiveMotif>;
  collectiveMotifsLoaded: boolean;
  collectiveMotifsPromise: Promise<void> | null;

  auditsById: Record<string, AuditEntry>;
  auditShardIndex: AuditShardIndexDoc | null;
  auditShardPromises: Map<string, Promise<void>>;
  auditShardsLoaded: Set<string>;
  auditsIndexLoaded: boolean;
  auditsIndexPromise: Promise<void> | null;

  unresolvedById: Record<string, UnresolvedEntry>;
  unresolvedByCitId: Record<string, UnresolvedEntry>;
  unresolvedBySourceKey: Record<string, UnresolvedEntry[]>;
  unresolvedLoaded: boolean;
  unresolvedPromise: Promise<void> | null;

  flatTocList: TocEntry[];
  tocById: Record<string, TocEntry>;
  tocIndexById: Record<string, number>;
  themesById: Record<string, ThemeItem>;
  triadsByMaamarId: Record<string, LineageTriadItem>;
  sourcesByRef: Record<string, readonly SourceAppearance[]>;
  maamarCache: Record<string, Maamar>;
  expandedTocGroups: Set<string>;
  openNoteSegs: Set<string>;
  returnTrail: ReturnTrailEntry[];

  currentMaamarId: string | null;
  currentMaamar: Maamar | null;
  currentSegIndex: number | null;
  currentSubSegIndex: number | null;
  highlightedKushyaId: string | null;
  kinyanRevealed: Set<string>;
  continueReading: AppBridgeSnapshot["continueReading"];

  activeDrawerCit: Citation | null;
  activeDrawerAnchorIdx: number | null;
  activeDrawerFootnoteNum: number | null;
  activeDrawerAuditId: string | null;
  activeDrawerParallelId: string | null;
  activeDrawerParallel: Parallel | null;
  activeDrawerSelfRefId: string | null;
  activeDrawerSelfRef: SelfRef | null;
  iyunStreamFilter: string;
  iyunCourtFilter: string;

  isProvenanceModalOpen: boolean;
  activeModalType: ModalType;
  studyHubTab: StudyHubTab;
  mistakeModalTab: MistakeModalTab;
  mistakeFilterCategory: string;
  mistakeDraft: MistakeDraft | null;
  mistakeConfirmClear: boolean;
  isDisplayPrefsOpen: boolean;
  isMobileControlsOpen: boolean;
  isMobileTocOpen: boolean;

  topicSubtab: TopicSubtab;
  topicNodeId: string | null;
  topicNodeFromMaamarId: string | null;
  topicQuery: string;
  sourceCorpusFilter: string;
  sourceQuery: string;
  focusedThemeId: string | null;

  lastReaderRoute: RouteInput | null;
  lastTopicsRoute: RouteInput | null;
  lastSourcesRoute: RouteInput | null;
  lastThemesRoute: RouteInput | null;
}

function findSubSegForCitation(
  maamar: Maamar | null,
  cit: Citation | null,
  showPunct: boolean,
): number | null {
  if (maamar === null || cit === null || !showPunct) return null;
  const seg = maamar.segments.find((s) => s.seg_index === cit.seg_index);
  if (
    seg === undefined ||
    (seg.discourse_role === "year_header" && seg.source_raw.length < 40)
  ) {
    return null;
  }
  const subs = seg.editorial?.sub_segments;
  if (subs === undefined || subs.length < 2) return null;
  const pos = cit.source_anchor?.char_start ?? 0;
  const match = subs.find((sub) => pos >= sub.raw_start && pos <= sub.raw_end);
  return match?.sub_index ?? subs[0]?.sub_index ?? null;
}

function findSegmentTargetEl(
  seg: number | null,
  sub: number | null = null,
): HTMLElement | null {
  if (seg !== null && sub !== null) {
    const subEl = document.getElementById(
      `seg-${String(seg)}-${String(sub)}`,
    );
    if (subEl !== null) return subEl;
  }
  if (seg !== null) {
    return document.getElementById(`seg-${String(seg)}`);
  }
  return null;
}

type MutableSnapshotPatch = {
  -readonly [K in keyof AppBridgeSnapshot]?: AppBridgeSnapshot[K];
};

function setsHaveSameMembers(a: ReadonlySet<string>, b: ReadonlySet<string>): boolean {
  if (a.size !== b.size) return false;
  for (const item of a) {
    if (!b.has(item)) return false;
  }
  return true;
}

function detectVisibleReaderPosition(): {
  readonly seg: number | null;
  readonly sub: number | null;
} {
  if (window.scrollY < 90) return { seg: null, sub: null };
  const segBlocks = document.querySelectorAll<HTMLElement>(
    "#sefer-sheet .segment-block[data-seg]",
  );
  if (segBlocks.length === 0) return { seg: null, sub: null };

  const topBarH =
    document.querySelector(".top-bar")?.getBoundingClientRect().height ?? 60;
  const readingLine = Math.round(topBarH + 48);

  let lo = 0;
  let hi = segBlocks.length - 1;
  let activeBlock: HTMLElement | null = null;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const block = segBlocks[mid];
    if (block !== undefined && block.getBoundingClientRect().top <= readingLine) {
      activeBlock = block;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  if (activeBlock === null) return { seg: null, sub: null };

  const segParsed = Number(activeBlock.dataset["seg"]);
  const segNum = Number.isFinite(segParsed) && segParsed > 0 ? segParsed : null;
  if (segNum === null) return { seg: null, sub: null };

  const subBlocks = activeBlock.querySelectorAll<HTMLElement>(
    ".sub-segment-block[data-sub]",
  );
  let subNum: number | null = null;
  if (subBlocks.length > 0) {
    let sLo = 0;
    let sHi = subBlocks.length - 1;
    let activeSub = subBlocks[0];
    while (sLo <= sHi) {
      const sMid = (sLo + sHi) >> 1;
      const sb = subBlocks[sMid];
      if (sb !== undefined && sb.getBoundingClientRect().top <= readingLine) {
        activeSub = sb;
        sLo = sMid + 1;
      } else {
        sHi = sMid - 1;
      }
    }
    if (activeSub !== undefined) {
      const subParsed = Number(activeSub.dataset["sub"]);
      subNum =
        Number.isFinite(subParsed) && subParsed > 0 ? subParsed : null;
    }
  }
  return { seg: segNum, sub: subNum };
}

export function App(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const activeView = useAppSelector((s) => s.activeView);
  const visitedViews = useAppSelector((s) => s.visitedViews);
  const focusMode = useAppSelector((s) => s.focusMode);
  const isDrawerDockedPref = useAppSelector((s) => s.isDrawerDocked);
  const activeModalType = useAppSelector((s) => s.activeModalType);
  const isMobileTocOpen = useAppSelector((s) => s.isMobileTocOpen);
  const isDisplayPrefsOpen = useAppSelector((s) => s.isDisplayPrefsOpen);
  const isMobileControlsOpen = useAppSelector((s) => s.isMobileControlsOpen);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);

  const { isHidden: isTopBarHidden, reveal: revealTopBar } = useScrollHeader(
    isDisplayPrefsOpen || isMobileControlsOpen || isMobileTocOpen,
    `${activeView}:${currentMaamarId ?? ""}`,
  );

  const cit = useAppSelector((s) => s.activeDrawerCit);
  const par = useAppSelector((s) => s.activeDrawerParallel);
  const auditId = useAppSelector((s) => s.activeDrawerAuditId);
  const sr = useAppSelector((s) => s.activeDrawerSelfRef);

  const [viewportFlags, setViewportFlags] = useState<{
    readonly isMobileViewport: boolean;
    readonly isDesktopDockViewport: boolean;
  }>(() => {
    const w = typeof window !== "undefined" ? window.innerWidth : 1280;
    return {
      isMobileViewport: w <= MOBILE_BREAKPOINT,
      isDesktopDockViewport: w >= DESKTOP_DOCK_BREAKPOINT,
    };
  });

  const topBarRef = useRef<HTMLElement | null>(null);
  const tocSidebarRef = useRef<HTMLElement | null>(null);
  const drawerRef = useRef<HTMLElement | null>(null);
  const drawerBackdropRef = useRef<HTMLDivElement | null>(null);
  const drawerBodyRef = useRef<HTMLDivElement | null>(null);
  const modalBackdropRef = useRef<HTMLDivElement | null>(null);
  const modalCardRef = useRef<HTMLDivElement | null>(null);
  const modalBodyRef = useRef<HTMLDivElement | null>(null);

  const ctrlRef = useRef<ControllerState | null>(null);
  const router = useAppRouter();

  useEffect(() => {
    const initialThemeRaw =
      document.documentElement.getAttribute("data-theme");
    const initialTheme: Theme =
      initialThemeRaw === "dark" || initialThemeRaw === "sepia"
        ? initialThemeRaw
        : "light";

    const st: ControllerState = {
      uiLang: readSavedLang(),
      theme: initialTheme,
      activeView: "reader",
      visitedViews: { reader: false, topics: false, sources: false, themes: false },
      tocAxis: "parsha",
      tocQuery: "",
      studyMode: "elucidated",
      readingLens: 3,
      showNikud: readSavedBool("sm_show_nikud", true),
      showPunct: readSavedBool("sm_show_punct", true),
      fontScale: readSavedFontScale(),
      fontFamily: readSavedEnum("sm_font_family", ["sbl", "david", "frank"], "frank"),
      density: readSavedEnum(
        "sm_density",
        ["compact", "standard", "spacious"],
        "standard",
      ),
      inlineRt: readSavedBool("sm_inline_rt", false),
      inlineTypos: readSavedBool("sm_inline_typos", false),
      quietMarkup: readSavedBool("sm_quiet_markup", false),
      showInlineSubheadings: readSavedBool("sm_inline_subheadings", true),
      showPivotBold: readSavedBool("sm_pivot_bold", false),
      focusMode: readSavedBool("sm_focus_mode", false),
      isDrawerDocked: readSavedBool("sm_drawer_docked", false),
      wordLookupMode: false,
      wordLookupTarget: null,
      wordLookupScrollY: null,
      isCompassOpen: false,
      compassTransitionSeq: 0,
      compassTransitionDir: "neutral",
      compassHistory: [],
      isBlueprintOpen: false,
      graphTrail: null,
      pinnedPanes: [],
      inlinePopinSegs: {},
      sharedLayer: null,

      manifest: null,
      toc: null,
      topics: null,
      sources: null,
      themes: null,
      graph: null,
      graphLoaded: false,
      graphPromise: null,
      themesLoaded: false,
      themesPromise: null,
      topicsLoaded: false,
      topicsPromise: null,
      sourcesLoaded: false,
      sourcesPromise: null,
      sourceShardsLoaded: new Set(),
      sourceShardPromises: new Map(),
      collectiveMotifs: null,
      collectiveMotifsById: {},
      collectiveMotifsLoaded: false,
      collectiveMotifsPromise: null,

      auditsById: {},
      auditShardIndex: null,
      auditShardPromises: new Map(),
      auditShardsLoaded: new Set(),
      auditsIndexLoaded: false,
      auditsIndexPromise: null,

      unresolvedById: {},
      unresolvedByCitId: {},
      unresolvedBySourceKey: {},
      unresolvedLoaded: false,
      unresolvedPromise: null,

      flatTocList: [],
      tocById: {},
      tocIndexById: {},
      themesById: {},
      triadsByMaamarId: {},
      sourcesByRef: {},
      maamarCache: {},
      expandedTocGroups: new Set(),
      openNoteSegs: new Set(),
      returnTrail: [],

      currentMaamarId: null,
      currentMaamar: null,
      currentSegIndex: null,
      currentSubSegIndex: null,
      highlightedKushyaId: null,
      kinyanRevealed: new Set(),
      continueReading: null,

      activeDrawerCit: null,
      activeDrawerAnchorIdx: null,
      activeDrawerFootnoteNum: null,
      activeDrawerAuditId: null,
      activeDrawerParallelId: null,
      activeDrawerParallel: null,
      activeDrawerSelfRefId: null,
      activeDrawerSelfRef: null,
      iyunStreamFilter: "all",
      iyunCourtFilter: "all",

      isProvenanceModalOpen: false,
      activeModalType: null,
      studyHubTab: "bookmarks",
      mistakeModalTab: "report",
      mistakeFilterCategory: "all",
      mistakeDraft: null,
      mistakeConfirmClear: false,
      isDisplayPrefsOpen: false,
      isMobileControlsOpen: false,
      isMobileTocOpen: false,

      topicSubtab: "concepts",
      topicNodeId: null,
      topicNodeFromMaamarId: null,
      topicQuery: "",
      sourceCorpusFilter: "all",
      sourceQuery: "",
      focusedThemeId: null,

      lastReaderRoute: null,
      lastTopicsRoute: null,
      lastSourcesRoute: null,
      lastThemesRoute: null,
    };
    ctrlRef.current = st;

    let toastTimer: ReturnType<typeof setTimeout> | undefined;
    let scrollSpyTimer: ReturnType<typeof setTimeout> | undefined;
    let adjPrefetchTimer: ReturnType<typeof setTimeout> | undefined;
    let progressRafId: number | null = null;
    let lastProgressPct = -1;
    let lastTopBarH = -1;
    let suppressScrollSpyUntil = 0;
    let routeTransitionDepth = 0;
    let mounted = true;

    const getDefaultMaamarId = (): string | null =>
      st.flatTocList[0]?.maamar_id ?? null;

    const getReaderBaseRoute = (overrides: RouteInput = {}): RouteInput => ({
      view: "reader",
      maamarId: st.currentMaamarId ?? getDefaultMaamarId(),
      seg: null,
      sub: null,
      footnote: null,
      anchor: null,
      audit: null,
      parallel: null,
      selfref: null,
      kushya: null,
      mode: st.studyMode,
      lens: st.readingLens,
      revealed: [],
      axis: st.tocAxis,
      q: st.tocQuery,
      modal: null,
      ...overrides,
    });

    const getCurrentStateRoute = (overrides: RouteInput = {}): RouteInput => {
      const modal = st.isProvenanceModalOpen ? "provenance" : null;
      if (st.activeView === "topics") {
        return {
          view: "topics",
          subtab: st.topicSubtab,
          q: st.topicQuery,
          modal,
          ...overrides,
        };
      }
      if (st.activeView === "sources") {
        return {
          view: "sources",
          corpus: st.sourceCorpusFilter,
          q: st.sourceQuery,
          modal,
          ...overrides,
        };
      }
      if (st.activeView === "themes") {
        return {
          view: "themes",
          themeId: st.focusedThemeId,
          modal,
          ...overrides,
        };
      }
      return getReaderBaseRoute({
        seg: st.currentSegIndex,
        sub: st.currentSubSegIndex,
        footnote:
          st.activeDrawerFootnoteNum !== null
            ? String(st.activeDrawerFootnoteNum)
            : null,
        anchor:
          st.activeDrawerFootnoteNum !== null ? st.activeDrawerAnchorIdx : null,
        audit: st.activeDrawerAuditId,
        parallel: st.activeDrawerParallelId,
        selfref: st.activeDrawerSelfRefId,
        kushya: st.highlightedKushyaId,
        revealed: serializeRevealedSet(st.kinyanRevealed),
        modal,
        ...overrides,
      });
    };

    const buildMaamarUrl = (
      maamarId: string,
      opts: {
        readonly seg?: number | null;
        readonly sub?: number | null;
        readonly kushya?: string | null;
        readonly footnote?: string | number | null;
        readonly anchor?: number | null;
        readonly audit?: string | null;
        readonly parallel?: string | null;
        readonly selfref?: string | null;
        readonly selfRef?: string | null;
        readonly revealed?: string | readonly string[] | null;
        readonly lens?: ReadingLensLevel | null;
        readonly preserveReaderPrefs?: boolean;
      } = {},
    ): string => {
      const preserve = opts.preserveReaderPrefs ?? true;
      return router.buildUrl({
        view: "reader",
        maamarId,
        seg: opts.seg ?? null,
        sub: opts.sub ?? null,
        kushya: opts.kushya ?? null,
        footnote:
          opts.footnote !== undefined && opts.footnote !== null
            ? String(opts.footnote)
            : null,
        anchor: opts.anchor ?? null,
        audit: opts.audit ?? null,
        parallel: opts.parallel ?? null,
        selfref: opts.selfref ?? opts.selfRef ?? null,
        mode: preserve ? st.studyMode : "elucidated",
        lens: opts.lens ?? (preserve ? st.readingLens : 3),
        revealed: opts.revealed ?? [],
        axis: preserve ? st.tocAxis : "parsha",
        q: preserve ? st.tocQuery : "",
        modal: null,
      });
    };

    const buildTopicsUrl = (
      subtab: TopicSubtab = st.topicSubtab,
      q: string = st.topicQuery,
    ): string => router.buildUrl({ view: "topics", subtab, q });

    const buildTopicNodeUrl = (
      nodeId: string,
      fromMaamarId: string | null = null,
    ): string =>
      router.buildUrl({
        view: "topics",
        subtab: "node",
        nodeId,
        fromMaamarId,
      });

    const buildSourcesUrl = (
      corpus: string = st.sourceCorpusFilter,
      q: string = st.sourceQuery,
    ): string => router.buildUrl({ view: "sources", corpus, q });

    const buildThemesUrl = (themeId: string | null = null): string =>
      router.buildUrl({ view: "themes", themeId });

    const getSelectionCtx = (): SelectionCaptureContext => ({
      activeView: st.activeView,
      currentMaamar: st.currentMaamar,
      currentSegIndex: st.currentSegIndex,
      currentSubSegIndex: st.currentSubSegIndex,
      buildMaamarUrl,
    });

    const showToast = (msg: string): void => {
      const dir = getUiDir(st.uiLang);
      patchAppBridgeSnapshot({ toast: { message: msg, visible: true, dir } });
      if (toastTimer !== undefined) clearTimeout(toastTimer);
      toastTimer = setTimeout(() => {
        patchAppBridgeSnapshot({ toast: { message: msg, visible: false, dir } });
      }, 2300);
    };

    const applyTheme = (theme: Theme, persist = false): void => {
      const normalized: Theme =
        theme === "dark" || theme === "sepia" ? theme : "light";
      st.theme = normalized;
      document.documentElement.setAttribute("data-theme", normalized);
      const metaTheme = document.getElementById("meta-theme-color");
      if (metaTheme !== null) {
        metaTheme.setAttribute("content", THEME_COLORS[normalized]);
      }
      if (persist) {
        try {
          localStorage.setItem("sm_theme", normalized);
        } catch {
          // ignore
        }
      }
      patchAppBridgeSnapshot({ theme: normalized });
    };

    const applyDisplayPrefsDom = (): void => {
      const root = document.documentElement;
      root.setAttribute("data-font", st.fontFamily);
      root.setAttribute("data-density", st.density);
      root.style.setProperty("--scale", String(st.fontScale));
      if (st.inlineRt) root.setAttribute("data-inline-rt", "true");
      else root.removeAttribute("data-inline-rt");
      if (st.inlineTypos) root.setAttribute("data-inline-typos", "true");
      else root.removeAttribute("data-inline-typos");
      if (st.quietMarkup) root.setAttribute("data-quiet-markup", "true");
      else root.removeAttribute("data-quiet-markup");
      if (st.focusMode) root.setAttribute("data-focus-mode", "true");
      else root.removeAttribute("data-focus-mode");
      root.setAttribute("data-reading-lens", String(st.readingLens));
      if (st.wordLookupMode) root.setAttribute("data-word-lookup", "true");
      else root.removeAttribute("data-word-lookup");
    };

    const updateDocumentTitle = (): void => {
      const dict = getUiStrings(st.uiLang);
      if (st.activeView === "topics") {
        document.title = `${dict.tabTopics} | ${dict.brandMain}`;
      } else if (st.activeView === "sources") {
        document.title = `${dict.tabSources} | ${dict.brandMain}`;
      } else if (st.activeView === "themes") {
        const thm =
          st.focusedThemeId !== null
            ? st.themesById[st.focusedThemeId]
            : undefined;
        document.title =
          thm !== undefined
            ? `${thm.title_he} | ${dict.brandMain}`
            : `${dict.tabThemes} | ${dict.brandMain}`;
      } else {
        const tocEntry =
          st.currentMaamarId !== null ? st.tocById[st.currentMaamarId] : undefined;
        document.title =
          tocEntry !== undefined
            ? `${tocEntry.header_he} | ${dict.brandMain}`
            : dict.pageTitle;
      }
    };

    const syncTopBarHeight = (): void => {
      const h = Math.round(
        topBarRef.current?.getBoundingClientRect().height ?? 60,
      );
      if (h !== lastTopBarH) {
        lastTopBarH = h;
        document.documentElement.style.setProperty("--topbar-h", `${String(h)}px`);
      }
    };

    const computeStaticLinkPatch = (): Partial<AppBridgeSnapshot> => {
      const readerHref =
        st.lastReaderRoute !== null
          ? router.buildUrl(st.lastReaderRoute)
          : "/";
      const topicsHref =
        st.lastTopicsRoute !== null
          ? router.buildUrl(st.lastTopicsRoute)
          : "/topics";
      const sourcesHref =
        st.lastSourcesRoute !== null
          ? router.buildUrl(st.lastSourcesRoute)
          : "/sources";
      const themesHref =
        st.lastThemesRoute !== null
          ? router.buildUrl(st.lastThemesRoute)
          : "/themes";
      const provenanceHref = router.buildUrl(
        getCurrentStateRoute({ modal: "provenance" }),
      );
      const cur = getAppBridgeSnapshot();
      const prev = cur.mainTabHrefs;
      const out: MutableSnapshotPatch = {};
      if (
        prev.reader !== readerHref ||
        prev.topics !== topicsHref ||
        prev.sources !== sourcesHref ||
        prev.themes !== themesHref
      ) {
        out.mainTabHrefs = {
          reader: readerHref,
          topics: topicsHref,
          sources: sourcesHref,
          themes: themesHref,
        };
      }
      if (cur.provenanceHref !== provenanceHref) {
        out.provenanceHref = provenanceHref;
      }
      return out;
    };

    const syncStaticLinkHrefs = (): void => {
      patchAppBridgeSnapshot(computeStaticLinkPatch());
    };

    const setUiLanguage = (lang: UiLang): void => {
      if (st.uiLang === lang) return;
      st.uiLang = lang;
      try {
        localStorage.setItem("sm_ui_lang", lang);
      } catch {
        // ignore
      }
      document.documentElement.setAttribute("data-ui-lang", lang);
      patchAppBridgeSnapshot({ uiLang: lang });
      updateDocumentTitle();
      requestAnimationFrame(syncTopBarHeight);
    };

    const closeMobileToc = (
      opts: { readonly restoreFocus?: boolean } = {},
    ): void => {
      if (!st.isMobileTocOpen) return;
      st.isMobileTocOpen = false;
      patchAppBridgeSnapshot({ isMobileTocOpen: false });
      if (opts.restoreFocus === true) {
        const btn = document.getElementById("btn-mobile-toc");
        if (btn !== null && btn.offsetParent !== null) btn.focus();
      }
    };

    const closeMobileControls = (
      opts: { readonly restoreFocus?: boolean } = {},
    ): void => {
      if (!st.isMobileControlsOpen) return;
      st.isMobileControlsOpen = false;
      patchAppBridgeSnapshot({ isMobileControlsOpen: false });
      if (opts.restoreFocus === true) {
        const btn = document.getElementById("btn-mobile-controls");
        if (btn !== null && btn.offsetParent !== null) btn.focus();
      }
    };

    const openMobileToc = (
      opts: { readonly focusTarget?: "close" | "search" } = {},
    ): void => {
      closeMobileControls();
      if (!st.isMobileTocOpen) {
        st.isMobileTocOpen = true;
        patchAppBridgeSnapshot({ isMobileTocOpen: true });
      }
      requestAnimationFrame(() => {
        tocSidebarRef.current
          ?.querySelector(".toc-maamar-btn.active")
          ?.scrollIntoView({ block: "nearest" });
        if (opts.focusTarget === "search") {
          document.getElementById("toc-search")?.focus();
        } else {
          document.getElementById("btn-close-toc")?.focus();
        }
      });
    };

    const openMobileControls = (): void => {
      closeMobileToc();
      if (!st.isMobileControlsOpen) {
        st.isMobileControlsOpen = true;
        patchAppBridgeSnapshot({ isMobileControlsOpen: true });
      }
    };

    const closeDisplayPrefs = (): void => {
      if (!st.isDisplayPrefsOpen) return;
      st.isDisplayPrefsOpen = false;
      patchAppBridgeSnapshot({ isDisplayPrefsOpen: false });
    };

    const toggleDisplayPrefs = (): void => {
      st.isDisplayPrefsOpen = !st.isDisplayPrefsOpen;
      if (st.isDisplayPrefsOpen && st.isMobileControlsOpen) {
        st.isMobileControlsOpen = false;
        patchAppBridgeSnapshot({
          isDisplayPrefsOpen: true,
          isMobileControlsOpen: false,
        });
      } else {
        patchAppBridgeSnapshot({ isDisplayPrefsOpen: st.isDisplayPrefsOpen });
      }
    };

    const scheduleSearchUrlSync = (): void => {
      router.scheduleSearchUrlSync(() => getCurrentStateRoute());
    };

    const flushSearchUrlSync = (): void => {
      router.flushSearchUrlSync(() => getCurrentStateRoute());
    };

    const ensureThemesLoaded = (): Promise<void> => {
      if (st.themesLoaded) return Promise.resolve();
      if (st.themesPromise !== null) return st.themesPromise;
      st.themesPromise = fetchThemes()
        .then((themesDoc) => {
          if (!mounted) return;
          st.themes = themesDoc;
          const byId: Record<string, ThemeItem> = {};
          for (const t of themesDoc.themes) {
            byId[t.theme_id] = t;
            for (const legId of t.legacy_theme_ids ?? []) {
              if (legId !== "" && byId[legId] === undefined) {
                byId[legId] = t;
              }
            }
          }
          st.themesById = byId;
          st.themesLoaded = true;
          patchAppBridgeSnapshot({ themes: themesDoc, themesById: byId });
        })
        .catch(() => {
          st.themesLoaded = true;
        });
      return st.themesPromise;
    };

    const ensureGraphLoaded = (): Promise<void> => {
      if (st.graphLoaded) return Promise.resolve();
      if (st.graphPromise !== null) return st.graphPromise;
      const graphPath = st.manifest?.entrypoints.beit_midrash_graph;
      if (graphPath === undefined || graphPath === "") {
        st.graphLoaded = true;
        return Promise.resolve();
      }
      st.graphPromise = fetchGraph(graphPath)
        .then((gDoc) => {
          if (!mounted) return;
          st.graph = gDoc;
          const byMid: Record<string, LineageTriadItem> = {};
          for (const tr of gDoc.lineage_triads ?? []) {
            if (tr.maamar_id !== "" && byMid[tr.maamar_id] === undefined) {
              byMid[tr.maamar_id] = tr;
            }
          }
          st.triadsByMaamarId = byMid;
          st.graphLoaded = true;
          patchAppBridgeSnapshot({ graph: gDoc, triadsByMaamarId: byMid });
        })
        .catch(() => {
          st.graph = null;
          st.triadsByMaamarId = {};
          st.graphLoaded = true;
        });
      return st.graphPromise;
    };

    const ensureTopicsLoaded = (): Promise<void> => {
      if (st.topicsLoaded) return Promise.resolve();
      if (st.topicsPromise !== null) return st.topicsPromise;
      st.topicsPromise = fetchTopics()
        .then((topicsDoc) => {
          if (!mounted) return;
          st.topics = topicsDoc;
          st.topicsLoaded = true;
          patchAppBridgeSnapshot({ topics: topicsDoc });
        })
        .catch(() => {
          st.topicsLoaded = true;
        });
      return st.topicsPromise;
    };

    const ensureSourcesLoaded = (): Promise<void> => {
      if (st.sourcesLoaded) return Promise.resolve();
      if (st.sourcesPromise !== null) return st.sourcesPromise;
      st.sourcesPromise = fetchSources()
        .then((sourcesDoc) => {
          if (!mounted) return;
          st.sources = sourcesDoc;
          const byRef: Record<string, SourceAppearance[]> = {};
          for (const corp of sourcesDoc.corpora) {
            for (const bk of corp.books) {
              for (const loc of bk.loci) {
                if (loc.sefaria_ref !== "") {
                  const existing = byRef[loc.sefaria_ref];
                  if (existing !== undefined) {
                    existing.push(...loc.appearances);
                  } else {
                    byRef[loc.sefaria_ref] = [...loc.appearances];
                  }
                }
              }
            }
          }
          st.sourcesByRef = byRef;
          st.sourcesLoaded = true;
          patchAppBridgeSnapshot({ sources: sourcesDoc, sourcesByRef: byRef });
        })
        .catch(() => {
          st.sourcesLoaded = true;
        });
      return st.sourcesPromise;
    };

    const ensureCollectiveMotifsLoaded = (): Promise<void> => {
      if (st.collectiveMotifsLoaded) return Promise.resolve();
      if (st.collectiveMotifsPromise !== null) return st.collectiveMotifsPromise;
      const cmPath = st.manifest?.entrypoints.collective_motifs;
      if (cmPath === undefined || cmPath === "") {
        st.collectiveMotifsLoaded = true;
        return Promise.resolve();
      }
      st.collectiveMotifsPromise = fetchCollectiveMotifs(cmPath)
        .then((cmDoc) => {
          if (!mounted) return;
          st.collectiveMotifs = cmDoc;
          const byId: Record<string, CollectiveMotif> = {};
          for (const m of cmDoc.motifs) {
            if (m.motif_id !== "") byId[m.motif_id] = m;
          }
          st.collectiveMotifsById = byId;
          st.collectiveMotifsLoaded = true;
          patchAppBridgeSnapshot({
            collectiveMotifs: cmDoc,
            collectiveMotifsById: byId,
          });
        })
        .catch(() => {
          st.collectiveMotifs = null;
          st.collectiveMotifsById = {};
          st.collectiveMotifsLoaded = true;
        });
      return st.collectiveMotifsPromise;
    };

    const ensureUnresolvedLoaded = (): Promise<void> => {
      if (st.unresolvedLoaded) return Promise.resolve();
      if (st.unresolvedPromise !== null) return st.unresolvedPromise;
      const unresPath = st.manifest?.entrypoints.unresolved_sources;
      if (unresPath === undefined || unresPath === "") {
        st.unresolvedLoaded = true;
        return Promise.resolve();
      }
      st.unresolvedPromise = fetchUnresolved(unresPath)
        .then((unresDoc) => {
          if (!mounted) return;
          st.unresolvedById = {};
          st.unresolvedByCitId = {};
          st.unresolvedBySourceKey = {};
          for (const entry of unresDoc.entries ?? []) {
            if (entry.unresolved_id !== "") {
              st.unresolvedById[entry.unresolved_id] = entry;
            }
            if (entry.citation_id !== "") {
              st.unresolvedByCitId[entry.citation_id] = entry;
            }
            if (entry.source_key !== undefined && entry.source_key !== "") {
              const list = st.unresolvedBySourceKey[entry.source_key] ?? [];
              list.push(entry);
              st.unresolvedBySourceKey[entry.source_key] = list;
            }
          }
          st.unresolvedLoaded = true;
          patchAppBridgeSnapshot({
            unresolvedById: { ...st.unresolvedById },
            unresolvedByCitId: { ...st.unresolvedByCitId },
            unresolvedBySourceKey: { ...st.unresolvedBySourceKey },
          });
        })
        .catch(() => {
          st.unresolvedLoaded = true;
        });
      return st.unresolvedPromise;
    };

    const ensureAuditIndexLoaded = (): Promise<void> => {
      if (st.auditsIndexLoaded) return Promise.resolve();
      if (st.auditsIndexPromise !== null) return st.auditsIndexPromise;
      const audPath = st.manifest?.entrypoints.audits;
      if (audPath === undefined || audPath === "") {
        st.auditsIndexLoaded = true;
        return Promise.resolve();
      }
      st.auditsIndexPromise = fetchAuditShard(audPath)
        .then(async (audDoc) => {
          if (!mounted) return;
          if (audDoc.audits !== undefined) {
            for (const a of audDoc.audits) {
              st.auditsById[a.audit_id] = a;
            }
            st.auditsIndexLoaded = true;
            patchAppBridgeSnapshot({ auditsById: { ...st.auditsById } });
            return;
          }
          if (audDoc.files !== undefined) {
            st.auditShardIndex = audDoc;
            const globalPath =
              st.manifest?.entrypoints.audits_global ?? "data/audits/global.json";
            try {
              const gDoc = await fetchAuditShard(globalPath);
              for (const a of gDoc.audits ?? []) {
                st.auditsById[a.audit_id] = a;
              }
            } catch {
              // ignore missing global shard
            }
            st.auditShardsLoaded.add("global");
            st.auditsIndexLoaded = true;
            patchAppBridgeSnapshot({ auditsById: { ...st.auditsById } });
            return;
          }
          st.auditsIndexLoaded = true;
        })
        .catch(() => {
          st.auditsIndexLoaded = true;
        });
      return st.auditsIndexPromise;
    };

    const ensureAuditsForSection = async (
      sectionId: string | undefined | null,
    ): Promise<void> => {
      await ensureAuditIndexLoaded();
      if (sectionId === undefined || sectionId === null || st.auditShardIndex === null) {
        return;
      }
      const secKey = sectionId.trim();
      if (secKey === "" || st.auditShardsLoaded.has(secKey)) return;
      const existing = st.auditShardPromises.get(secKey);
      if (existing !== undefined) return existing;

      const shardsMap = st.auditShardIndex.shards ?? {};
      if (Object.keys(shardsMap).length > 0 && !(secKey in shardsMap)) {
        st.auditShardsLoaded.add(secKey);
        return;
      }
      const pattern =
        st.manifest?.entrypoints.audits_shard_pattern ??
        "data/audits/{section_id}.json";
      const relPath = pattern.replace("{section_id}", secKey);
      const p = fetchAuditShard(relPath)
        .then((audDoc) => {
          const items = audDoc.audits ?? [];
          for (const a of items) {
            st.auditsById[a.audit_id] = a;
          }
          st.auditShardsLoaded.add(secKey);
          if (items.length > 0) {
            patchAppBridgeSnapshot({ auditsById: { ...st.auditsById } });
          }
        })
        .catch(() => {
          st.auditShardsLoaded.add(secKey);
        });
      st.auditShardPromises.set(secKey, p);
      return p;
    };

    const ensureAuditLoaded = async (
      auditId: string | null,
      sectionHint: string | null = null,
    ): Promise<AuditEntry | null> => {
      await ensureAuditIndexLoaded();
      if (auditId === null || auditId === "") return null;
      const direct = st.auditsById[auditId];
      if (direct !== undefined) return direct;

      const sec = sectionHint ?? inferAuditSectionFromId(auditId);
      if (sec !== null && sec !== "") {
        await ensureAuditsForSection(sec);
        const afterSec = st.auditsById[auditId];
        if (afterSec !== undefined) return afterSec;
      }
      for (const rel of st.auditShardIndex?.files ?? []) {
        const fname = rel.split("/").pop() ?? "";
        const secKey = fname.replace(/\.json$/i, "");
        if (secKey === "" || st.auditShardsLoaded.has(secKey)) continue;
        await ensureAuditsForSection(secKey);
        const found = st.auditsById[auditId];
        if (found !== undefined) return found;
      }
      return st.auditsById[auditId] ?? null;
    };

    const CITATION_CATEGORY_TO_SOURCE_SHARD: Readonly<Record<string, string>> = {
      acharonim_chassidus: "chassidus_acharonim",
      chassidus: "chassidus_acharonim",
      acharonim: "chassidus_acharonim",
      mishnah: "mishnah_tosefta",
      tosefta: "mishnah_tosefta",
      zohar: "zohar_kabbalah",
      kabbalah: "zohar_kabbalah",
      self: "shem_mishmuel",
    };

    const ensureSourcesForCategory = (category: string | undefined): Promise<void> => {
      const manifestPath =
        st.manifest?.entrypoints.sources_manifest ?? "data/indexes/sources_manifest.json";
      if (!hasDataModule(manifestPath)) {
        return ensureSourcesLoaded();
      }
      const rawCat = (category ?? "").trim().toLowerCase();
      const cat = CITATION_CATEGORY_TO_SOURCE_SHARD[rawCat] ?? rawCat;
      if (cat === "" || st.sourceShardsLoaded.has(cat)) return Promise.resolve();
      const existing = st.sourceShardPromises.get(cat);
      if (existing !== undefined) return existing;

      const pattern =
        st.manifest?.entrypoints.sources_shard_pattern ??
        "data/indexes/sources/{category}.json";
      const shardPath = pattern.replace("{category}", cat);
      if (!hasDataModule(shardPath)) {
        st.sourceShardsLoaded.add(cat);
        return Promise.resolve();
      }
      const p = loadData<{
        readonly books?: readonly SourceBook[];
        readonly corpora?: readonly SourceCorpus[];
      }>(shardPath)
        .then((doc) => {
          if (!mounted) return;
          const books =
            doc.books ??
            (doc.corpora ?? []).flatMap((c) => c.books);
          const nextByRef: Record<string, SourceAppearance[]> = {};
          for (const [k, v] of Object.entries(st.sourcesByRef)) {
            nextByRef[k] = [...v];
          }
          for (const bk of books) {
            for (const loc of bk.loci) {
              if (loc.sefaria_ref !== "") {
                const list = nextByRef[loc.sefaria_ref] ?? [];
                list.push(...loc.appearances);
                nextByRef[loc.sefaria_ref] = list;
              }
            }
          }
          st.sourcesByRef = nextByRef;
          st.sourceShardsLoaded.add(cat);
          patchAppBridgeSnapshot({ sourcesByRef: { ...st.sourcesByRef } });
        })
        .catch(() => {
          // Never negative-cache transient shard load failures; allow retry.
          st.sourceShardPromises.delete(cat);
        });
      st.sourceShardPromises.set(cat, p);
      return p;
    };

    const applyDrawerCloseToPatch = (patch: MutableSnapshotPatch): void => {
      if (
        st.activeDrawerCit === null &&
        st.activeDrawerAnchorIdx === null &&
        st.activeDrawerFootnoteNum === null &&
        st.activeDrawerAuditId === null &&
        st.activeDrawerParallelId === null &&
        st.activeDrawerParallel === null &&
        st.activeDrawerSelfRefId === null &&
        st.activeDrawerSelfRef === null
      ) {
        return;
      }
      st.activeDrawerCit = null;
      st.activeDrawerAnchorIdx = null;
      st.activeDrawerFootnoteNum = null;
      st.activeDrawerAuditId = null;
      st.activeDrawerParallelId = null;
      st.activeDrawerParallel = null;
      st.activeDrawerSelfRefId = null;
      st.activeDrawerSelfRef = null;
      patch.activeDrawerCit = null;
      patch.activeDrawerAnchorIdx = null;
      patch.activeDrawerFootnoteNum = null;
      patch.activeDrawerAuditId = null;
      patch.activeDrawerParallelId = null;
      patch.activeDrawerParallel = null;
      patch.activeDrawerSelfRefId = null;
      patch.activeDrawerSelfRef = null;
    };

    const applyModalCloseToPatch = (patch: MutableSnapshotPatch): void => {
      if (!st.isProvenanceModalOpen && st.activeModalType === null) return;
      st.isProvenanceModalOpen = false;
      st.activeModalType = null;
      patch.activeModalType = null;
    };

    const closeDrawerByNav = (): void => {
      void router.navigate(
        getCurrentStateRoute({
          footnote: null,
          anchor: null,
          audit: null,
          parallel: null,
          selfref: null,
        }),
        { info: { preserveFocus: true } },
      );
    };

    const stepCitationInDrawer = (delta: number): void => {
      const m = st.currentMaamar;
      if (m === null) return;
      const numbered = getNumberedCitations(m);
      if (numbered.length === 0) return;
      let idx = numbered.findIndex(
        (c) => c._num === st.activeDrawerFootnoteNum,
      );
      if (idx < 0) idx = delta > 0 ? 0 : numbered.length - 1;
      else idx = (idx + delta + numbered.length) % numbered.length;
      const target = numbered[idx];
      if (target === undefined) return;
      void router.navigate(
        getCurrentStateRoute({
          maamarId: m.maamar_id,
          seg: target.seg_index,
          sub: findSubSegForCitation(m, target, st.showPunct),
          footnote: String(target._num),
          anchor: null,
          audit: null,
          parallel: null,
          selfref: null,
        }),
        { info: { preserveFocus: true } },
      );
    };

    const closeProvenanceModalState = (): void => {
      if (!st.isProvenanceModalOpen && st.activeModalType === null) return;
      st.isProvenanceModalOpen = false;
      st.activeModalType = null;
      patchAppBridgeSnapshot({ activeModalType: null });
    };

    const closeActiveModal = (): void => {
      if (st.isProvenanceModalOpen) {
        void router.navigate(getCurrentStateRoute({ modal: null }), {
          info: { preserveFocus: true },
        });
        return;
      }
      closeProvenanceModalState();
    };

    const openModalShell = (type: ModalType): void => {
      st.activeModalType = type;
      patchAppBridgeSnapshot({ activeModalType: type });
    };

    const openSearchModal = (): void => {
      openModalShell("search");
    };

    const openPrintModal = (): void => { openModalShell("print"); };
    const openShortcutsModal = (): void => { openModalShell("shortcuts"); };
    const openStudyHubModal = (): void => { openModalShell("study"); };

    const buildCurrentMistakeLocation = (
      overrides: Partial<MistakeLocation> = {},
    ): Partial<MistakeLocation> => {
      const m = st.currentMaamar;
      const segIndex =
        overrides.segIndex ??
        (st.activeView === "reader" ? st.currentSegIndex : null);
      const subIndex =
        overrides.subIndex ??
        (st.activeView === "reader" ? st.currentSubSegIndex : null);
      const fallbackUrl =
        st.activeView === "reader" && m !== null
          ? buildMaamarUrl(m.maamar_id, {
              seg: segIndex,
              sub: subIndex,
              footnote:
                st.activeDrawerFootnoteNum !== null
                  ? String(st.activeDrawerFootnoteNum)
                  : null,
              audit: st.activeDrawerAuditId,
              parallel: st.activeDrawerParallelId,
              selfref: st.activeDrawerSelfRefId,
            })
          : window.location.pathname + window.location.search;

      return {
        view: st.activeView,
        urlPath: fallbackUrl,
        maamarId: st.activeView === "reader" && m !== null ? m.maamar_id : null,
        maamarHeaderHe:
          st.activeView === "reader" && m !== null ? m.title.header_he : null,
        segIndex,
        subIndex,
        targetType: "segment",
        targetId: null,
        targetRef: null,
        targetSnippet: null,
        ...overrides,
      };
    };

    const inferOpenDrawerMistakeDefaults = (): {
      readonly category: MistakeCategoryId;
      readonly selectedText: string;
      readonly location: Partial<MistakeLocation>;
    } | null => {
      if (st.activeDrawerCit !== null) {
        const cit = st.activeDrawerCit;
        const aIdx = st.activeDrawerAnchorIdx ?? 0;
        const activeAnchor =
          aIdx > 0 ? cit.extra_anchors?.[aIdx - 1] : cit.source_anchor;
        return {
          category: "citation",
          selectedText: (activeAnchor?.exact_text ?? "").trim(),
          location: {
            targetType: "citation",
            targetId: cit.citation_id,
            targetRef: formatRefUi(cit.sefaria_ref, cit.display_ref_he),
            targetSnippet: (cit.canonical_excerpt_he ?? "").slice(0, 140).trim(),
            segIndex: cit.seg_index,
          },
        };
      }
      if (st.activeDrawerParallel !== null) {
        const par = st.activeDrawerParallel;
        return {
          category: "parallel",
          selectedText: (par.target_excerpt_he ?? "").slice(0, 140).trim(),
          location: {
            targetType: "parallel",
            targetId: par.parallel_id,
            targetRef: formatRefUi(par.sefaria_ref, par.display_ref_he),
            targetSnippet:
              typeof par.footnote_he === "string"
                ? par.footnote_he.slice(0, 140).trim()
                : "",
            segIndex: par.seg_index,
          },
        };
      }
      if (st.activeDrawerSelfRef !== null) {
        const sr = st.activeDrawerSelfRef;
        return {
          category: "citation",
          selectedText: (sr.source_anchor?.exact_text ?? "").trim(),
          location: {
            targetType: "self_ref",
            targetId: sr.self_ref_id,
            targetRef: sr.display_ref_he ?? sr.target_unit_ref ?? null,
            targetSnippet: (sr.target_excerpt_he ?? "").slice(0, 140).trim(),
            segIndex: sr.seg_index,
          },
        };
      }
      return null;
    };

    const formatMistakeLocationSummary = (
      loc: Partial<MistakeLocation> = {},
    ): string => {
      const dict = getUiStrings(st.uiLang);
      if (loc.maamarId !== undefined && loc.maamarId !== null && loc.maamarId !== "") {
        const segIdx = loc.segIndex ?? null;
        const subIdx = loc.subIndex ?? null;
        const segLabel =
          segIdx !== null
            ? st.uiLang === "en"
              ? `Seg. ${String(segIdx)}${subIdx !== null ? `.${String(subIdx)}` : ""}`
              : `אות ${intToGematria(segIdx)}${subIdx !== null ? ` · ${String(subIdx)}` : ""}`
            : "";
        return [loc.maamarHeaderHe ?? loc.maamarId, segLabel]
          .filter((x) => x !== "")
          .join(" · ");
      }
      const viewNames: Record<string, string> = {
        reader: dict.tabReader,
        topics: dict.tabTopics,
        sources: dict.tabSources,
        themes: dict.tabThemes,
      };
      return (
        viewNames[loc.view ?? ""] ??
        loc.view ??
        (st.uiLang === "en" ? "Current Page" : "עמוד נוכחי")
      );
    };

    const openMistakeModal = (
      opts: {
        readonly tab?: MistakeModalTab;
        readonly category?: MistakeCategoryId;
        readonly selectedText?: string;
        readonly context?: string;
        readonly location?: Partial<MistakeLocation>;
        readonly editingId?: string | null;
      } = {},
    ): void => {
      hideSelectionToolbar();
      hidePreviewPopover();
      hideRtPopover();

      const drawerDefaults =
        opts.location === undefined ? inferOpenDrawerMistakeDefaults() : null;
      const hasExplicitContext =
        (opts.editingId !== undefined && opts.editingId !== null) ||
        opts.category !== undefined ||
        (opts.selectedText !== undefined && opts.selectedText !== "") ||
        (opts.context !== undefined && opts.context !== "") ||
        opts.location !== undefined ||
        drawerDefaults !== null;
      st.mistakeModalTab =
        opts.tab ??
        (hasExplicitContext
          ? "report"
          : getMistakeCount() > 0
            ? "queue"
            : "report");
      st.mistakeConfirmClear = false;

      const existing =
        opts.editingId !== undefined && opts.editingId !== null
          ? getMistakes().find((m) => m.id === opts.editingId)
          : undefined;
      st.mistakeDraft =
        existing !== undefined
          ? {
              editingId: existing.id,
              category: existing.category,
              selectedText: existing.selectedText,
              context: existing.context,
              location: existing.location,
            }
          : {
              editingId: null,
              category:
                opts.category ?? drawerDefaults?.category ?? "nikud",
              selectedText:
                opts.selectedText ?? drawerDefaults?.selectedText ?? "",
              context: opts.context ?? "",
              location: buildCurrentMistakeLocation(
                opts.location ?? drawerDefaults?.location ?? {},
              ),
            };

      st.activeModalType = "mistakes";
      patchAppBridgeSnapshot({
        mistakeRevision: getAppBridgeSnapshot().mistakeRevision + 1,
        mistakeModalTab: st.mistakeModalTab,
        mistakeConfirmClear: st.mistakeConfirmClear,
        mistakeDraft: st.mistakeDraft,
        activeModalType: "mistakes",
      });
    };

    const toggleFocusMode = (): void => {
      st.focusMode = !st.focusMode;
      try {
        localStorage.setItem("sm_focus_mode", String(st.focusMode));
      } catch {
        // ignore
      }
      applyDisplayPrefsDom();
      patchAppBridgeSnapshot({ focusMode: st.focusMode });
    };

    const toggleNikud = (): void => {
      st.showNikud = !st.showNikud;
      try {
        localStorage.setItem("sm_show_nikud", String(st.showNikud));
      } catch {
        // ignore
      }
      patchAppBridgeSnapshot({ showNikud: st.showNikud });
    };

    const togglePunct = (): void => {
      st.showPunct = !st.showPunct;
      try {
        localStorage.setItem("sm_show_punct", String(st.showPunct));
      } catch {
        // ignore
      }
      patchAppBridgeSnapshot({ showPunct: st.showPunct });
    };

    const stepFontScale = (delta: number): void => {
      st.fontScale = Math.max(
        0.82,
        Math.min(1.35, Number((st.fontScale + delta).toFixed(2))),
      );
      document.documentElement.style.setProperty("--scale", String(st.fontScale));
      try {
        localStorage.setItem("sm_font_scale", String(st.fontScale));
      } catch {
        // ignore
      }
      patchAppBridgeSnapshot({ fontScale: st.fontScale });
    };

    const cycleTheme = (): void => {
      const cur = document.documentElement.getAttribute("data-theme");
      const next: Theme =
        cur === "light" ? "sepia" : cur === "sepia" ? "dark" : "light";
      applyTheme(next, true);
    };

    const copySegmentWithAttribution = (
      rawText: string,
      segIndex: number,
    ): void => {
      const m = st.currentMaamar;
      const dict = getUiStrings(st.uiLang);
      const textOut = st.showNikud ? rawText : stripNikudStr(rawText);
      const segLabel =
        st.uiLang === "en"
          ? `Seg. ${String(segIndex)}`
          : `אות ${intToGematria(segIndex)}`;
      const url =
        window.location.origin +
        buildMaamarUrl(m?.maamar_id ?? "", { seg: segIndex });
      const full = `${textOut.trim()}\n\n— שם משמואל, ${m?.title.header_he ?? ""}, ${segLabel}\n${url}`;
      void navigator.clipboard
        .writeText(full)
        .then(() => { showToast(dict.copiedToast); })
        .catch(() => undefined);
    };

    const findChainTargetHref = (node: {
      readonly citation_id?: string;
    }): string | null => {
      const m = st.currentMaamar;
      if (m === null || node.citation_id === undefined) return null;
      const targetCit = getNumberedCitations(m).find(
        (x) => x.citation_id === node.citation_id,
      );
      if (targetCit === undefined) return null;
      return router.buildUrl(
        getReaderBaseRoute({
          maamarId: m.maamar_id,
          seg: targetCit.seg_index,
          sub: findSubSegForCitation(m, targetCit, st.showPunct),
          footnote: String(targetCit._num),
          audit: null,
          kushya: st.highlightedKushyaId,
          revealed: serializeRevealedSet(st.kinyanRevealed),
        }),
      );
    };

    const applyRoute = async (
      route: ParsedRoute,
      navCtx: Partial<RouteContext> & {
        readonly info?: {
          readonly source?: string;
          readonly isInitial?: boolean;
          readonly forceScroll?: boolean;
        } | null;
      } = {},
    ): Promise<void> => {
      const info = navCtx.info ?? null;

      if (info?.source === "scroll-sync") {
        st.currentSegIndex = route.seg;
        st.currentSubSegIndex = route.sub;
        st.lastReaderRoute = { ...route, view: "reader", modal: null };
        patchAppBridgeSnapshot({
          currentSegIndex: route.seg,
          currentSubSegIndex: route.sub,
          ...computeStaticLinkPatch(),
        });
        return;
      }

      if (info?.source === "search-input") {
        if (route.view === "reader") {
          st.lastReaderRoute = { ...route, view: "reader", modal: null };
        } else if (route.view === "topics") {
          st.lastTopicsRoute = { ...route, view: "topics", modal: null };
        } else if (route.view === "sources") {
          st.lastSourcesRoute = { ...route, view: "sources", modal: null };
        }
        syncStaticLinkHrefs();
        return;
      }

      closeAllEntityPopups();

      if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
      routeTransitionDepth += 1;

      try {
        hideRtPopover();
        closeMobileControls();

        const prevView = st.activeView;
        const prevMaamarId = st.currentMaamarId;
        const prevSeg = st.currentSegIndex;
        const prevSub = st.currentSubSegIndex;
        const prevFootnote =
          st.activeDrawerFootnoteNum !== null
            ? String(st.activeDrawerFootnoteNum)
            : null;
        const prevAnchor = st.activeDrawerAnchorIdx;
        const prevAudit = st.activeDrawerAuditId;
        const prevParallel = st.activeDrawerParallelId;
        const prevSelfref = st.activeDrawerSelfRefId;
        const prevModal = st.isProvenanceModalOpen ? "provenance" : null;
        const prevKushya = st.highlightedKushyaId;
        const prevMode = st.studyMode;
        const prevLens = st.readingLens;
        const prevAxis = st.tocAxis;
        const prevQuery = st.tocQuery;
        const prevRevealed = st.kinyanRevealed;

        const targetView: ActiveView =
          route.view === "topics" ||
          route.view === "sources" ||
          route.view === "themes"
            ? route.view
            : "reader";

        const fallbackId = targetView === "reader" ? getDefaultMaamarId() : null;
        const resolvedMaamarId =
          targetView === "reader"
            ? route.maamarId !== null && st.tocById[route.maamarId] !== undefined
              ? route.maamarId
              : fallbackId
            : null;

        const keepMobileTocOpen =
          targetView === "reader" &&
          prevView === "reader" &&
          resolvedMaamarId === prevMaamarId &&
          route.seg === prevSeg &&
          route.sub === prevSub &&
          route.footnote === prevFootnote &&
          (route.anchor ?? null) === (prevAnchor ?? null) &&
          route.audit === prevAudit &&
          route.parallel === prevParallel &&
          route.selfref === prevSelfref &&
          route.modal === prevModal &&
          route.kushya === prevKushya &&
          route.mode === prevMode &&
          route.lens === prevLens &&
          (route.axis !== prevAxis || route.q !== prevQuery);

        if (!keepMobileTocOpen) closeMobileToc();

        st.activeView = targetView;
        const patch: MutableSnapshotPatch = { activeView: targetView };
        if (!st.visitedViews[targetView]) {
          st.visitedViews = { ...st.visitedViews, [targetView]: true };
          patch.visitedViews = st.visitedViews;
        }

        if (targetView === "reader") {
          const maamarId = resolvedMaamarId;
          const tocEntry =
            maamarId !== null ? st.tocById[maamarId] : undefined;

          if (
            route.isUnknownPath ||
            (route.maamarId !== null && st.tocById[route.maamarId] === undefined)
          ) {
            if (maamarId !== null) {
              window.history.replaceState(
                null,
                "",
                router.buildUrl({ view: "reader", maamarId }),
              );
            }
          }

          const nextRevealed = parseRevealedParam(route.revealed);
          const maamarChanged = maamarId !== prevMaamarId;
          let returnTrailMutated = false;
          if (maamarChanged) {
            st.iyunStreamFilter = "all";
            st.iyunCourtFilter = "all";
            if (
              prevMaamarId !== null &&
              info?.source !== "return-trail" &&
              info?.isInitial !== true
            ) {
              const prevTitle = st.tocById[prevMaamarId]?.header_he ?? prevMaamarId;
              st.returnTrail = [
                ...st.returnTrail,
                {
                  maamarId: prevMaamarId,
                  segIndex: prevSeg,
                  subIndex: prevSub,
                  titleHe: prevTitle,
                },
              ].slice(-6);
              returnTrailMutated = true;
            }
          }
          const segChanged = route.seg !== prevSeg || route.sub !== prevSub;

          st.currentMaamarId = maamarId;
          st.currentSegIndex = route.seg;
          st.currentSubSegIndex = route.sub;
          st.tocAxis = route.axis;
          st.tocQuery = route.q;
          st.studyMode = route.mode;
          st.readingLens = route.lens;
          st.highlightedKushyaId = route.kushya;
          st.kinyanRevealed = nextRevealed;
          if (st.wordLookupTarget !== null) {
            st.wordLookupTarget = null;
            patch.wordLookupTarget = null;
          }
          document.documentElement.setAttribute(
            "data-reading-lens",
            String(st.readingLens),
          );

          let maamarCacheMutated = false;
          if (
            maamarId !== null &&
            tocEntry !== undefined &&
            st.maamarCache[maamarId] === undefined
          ) {
            if (mounted && st.currentMaamar === null) {
              patchAppBridgeSnapshot({
                activeView: targetView,
                visitedViews: st.visitedViews,
                loadingMaamarHeaderHe: tocEntry.header_he,
              });
            }
            const loaded = await fetchMaamar(maamarId, tocEntry.shard_path);
            if (!mounted || navCtx.signal?.aborted === true) return;
            st.maamarCache[maamarId] = loaded;
            maamarCacheMutated = true;
            patch.loadingMaamarHeaderHe = null;
          }

          if (maamarId !== null && st.maamarCache[maamarId] !== undefined) {
            st.currentMaamar = st.maamarCache[maamarId];
            if (maamarChanged) {
              const prior = getLastRead();
              if (
                prior !== null &&
                prior.maamarId !== "" &&
                prior.maamarId !== maamarId
              ) {
                st.continueReading = prior;
              } else if (st.continueReading?.maamarId === maamarId) {
                st.continueReading = null;
              }
            }
            setLastRead({
              maamarId,
              segIndex: route.seg ?? 1,
              subIndex: route.sub ?? null,
              titleHe: tocEntry?.header_he ?? st.currentMaamar.title.header_he,
            });
          }

          if (adjPrefetchTimer !== undefined) clearTimeout(adjPrefetchTimer);
          const curIdx = maamarId !== null ? st.tocIndexById[maamarId] : undefined;
          if (curIdx !== undefined) {
            adjPrefetchTimer = setTimeout(() => {
              if (!mounted) return;
              const prevEntry = curIdx > 0 ? st.flatTocList[curIdx - 1] : undefined;
              const nextEntry =
                curIdx + 1 < st.flatTocList.length
                  ? st.flatTocList[curIdx + 1]
                  : undefined;
              if (prevEntry !== undefined && st.maamarCache[prevEntry.maamar_id] === undefined) {
                prefetchMaamarQuery(prevEntry.maamar_id, prevEntry.shard_path);
              }
              if (nextEntry !== undefined && st.maamarCache[nextEntry.maamar_id] === undefined) {
                prefetchMaamarQuery(nextEntry.maamar_id, nextEntry.shard_path);
              }
            }, 80);
          }

          suppressScrollSpyUntil = performance.now() + 350;
          if (maamarCacheMutated) {
            patch.maamarCache = { ...st.maamarCache };
          }
          patch.tocAxis = st.tocAxis;
          patch.tocQuery = st.tocQuery;
          patch.studyMode = st.studyMode;
          patch.readingLens = st.readingLens;
          patch.iyunStreamFilter = st.iyunStreamFilter;
          patch.iyunCourtFilter = st.iyunCourtFilter;
          if (returnTrailMutated) {
            patch.returnTrail = [...st.returnTrail];
          }
          patch.currentMaamarId = st.currentMaamarId;
          patch.currentMaamar = st.currentMaamar;
          patch.currentSegIndex = st.currentSegIndex;
          patch.currentSubSegIndex = st.currentSubSegIndex;
          patch.highlightedKushyaId = st.highlightedKushyaId;
          if (!setsHaveSameMembers(prevRevealed, nextRevealed)) {
            patch.kinyanRevealed = new Set(st.kinyanRevealed);
          }
          patch.continueReading = st.continueReading;

          st.lastReaderRoute = {
            ...route,
            view: "reader",
            maamarId,
            modal: null,
          };

          const overlayChanged =
            route.footnote !== prevFootnote ||
            (route.anchor ?? null) !== (prevAnchor ?? null) ||
            route.audit !== prevAudit ||
            route.parallel !== prevParallel ||
            route.selfref !== prevSelfref ||
            route.modal !== prevModal;
          if (overlayChanged) {
            suppressScrollSpyUntil = Math.max(
              suppressScrollSpyUntil,
              performance.now() + 350,
            );
          }

          const overlayOnly =
            !maamarChanged &&
            info?.isInitial !== true &&
            prevView === "reader" &&
            overlayChanged &&
            info?.forceScroll !== true;
          const kushyaActivated =
            route.kushya !== null && route.kushya !== prevKushya;
          const kushyaToggledOff =
            !maamarChanged && prevKushya !== null && route.kushya === null;
          const isPrefOnly =
            !maamarChanged &&
            prevView === "reader" &&
            info?.forceScroll !== true &&
            info?.source !== "kushya" &&
            !kushyaActivated &&
            (route.axis !== prevAxis ||
              route.q !== prevQuery ||
              info?.source === "reveal" ||
              route.mode !== prevMode ||
              route.lens !== prevLens ||
              kushyaToggledOff);

          const isCompassNav = info?.source === "compass" && st.isCompassOpen;
          requestAnimationFrame(() => {
            if (isCompassNav) {
              if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
              suppressScrollSpyUntil = performance.now() + 900;
              document.getElementById("compass-ego-graph")?.scrollIntoView({
                behavior: "smooth",
                block: "start",
              });
            } else if (info?.isInitial === true) {
              if (route.seg !== null) {
                if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
                suppressScrollSpyUntil = performance.now() + 900;
                findSegmentTargetEl(route.seg, route.sub)?.scrollIntoView({
                  behavior: "auto",
                  block: route.kushya !== null ? "center" : "start",
                });
              }
            } else if (!overlayOnly && !isPrefOnly) {
              if (
                route.seg !== null &&
                (segChanged ||
                  info?.forceScroll === true ||
                  info?.source === "kushya" ||
                  kushyaActivated ||
                  (!maamarChanged &&
                    route.kushya === prevKushya &&
                    route.mode === prevMode &&
                    route.lens === prevLens &&
                    route.axis === prevAxis &&
                    route.q === prevQuery))
              ) {
                if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
                suppressScrollSpyUntil = performance.now() + 900;
                findSegmentTargetEl(route.seg, route.sub)?.scrollIntoView({
                  behavior:
                    navCtx.navigationType === "traverse" ? "auto" : "smooth",
                  block: route.kushya !== null ? "center" : "start",
                });
              } else if (maamarChanged || prevView !== "reader") {
                if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
                suppressScrollSpyUntil = performance.now() + 900;
                window.scrollTo({
                  top: 0,
                  behavior: "auto",
                });
              }
            }
          });

          if (route.footnote !== null) {
            const numberedCits = getNumberedCitations(st.currentMaamar);
            const foundCit = resolveCitationParam(numberedCits, route.footnote);
            if (foundCit !== null) {
              if (isSourceTextUnavailable(foundCit) && !st.unresolvedLoaded) {
                await ensureUnresolvedLoaded();
                if (!mounted || navCtx.signal?.aborted === true) return;
              }
              void ensureAuditsForSection(st.currentMaamar?.section_id);
              void ensureSourcesForCategory(foundCit.category);
              if (foundCit.motif_id !== undefined && foundCit.motif_id !== "") {
                void ensureCollectiveMotifsLoaded();
              }
              const nextAnchorIdx = route.anchor ?? 0;
              st.activeDrawerCit = foundCit;
              st.activeDrawerAnchorIdx = nextAnchorIdx;
              st.activeDrawerFootnoteNum = foundCit._num;
              st.activeDrawerAuditId = null;
              st.activeDrawerParallelId = null;
              st.activeDrawerParallel = null;
              st.activeDrawerSelfRefId = null;
              st.activeDrawerSelfRef = null;
              patch.activeDrawerCit = foundCit;
              patch.activeDrawerAnchorIdx = nextAnchorIdx;
              patch.activeDrawerFootnoteNum = foundCit._num;
              patch.activeDrawerAuditId = null;
              patch.activeDrawerParallelId = null;
              patch.activeDrawerParallel = null;
              patch.activeDrawerSelfRefId = null;
              patch.activeDrawerSelfRef = null;
            } else {
              applyDrawerCloseToPatch(patch);
            }
          } else if (route.audit !== null) {
            if (st.auditsById[route.audit] === undefined) {
              await ensureAuditLoaded(route.audit, st.currentMaamar?.section_id);
              if (!mounted || navCtx.signal?.aborted === true) return;
            }
            st.activeDrawerCit = null;
            st.activeDrawerAnchorIdx = null;
            st.activeDrawerFootnoteNum = null;
            st.activeDrawerAuditId = route.audit;
            st.activeDrawerParallelId = null;
            st.activeDrawerParallel = null;
            st.activeDrawerSelfRefId = null;
            st.activeDrawerSelfRef = null;
            patch.activeDrawerCit = null;
            patch.activeDrawerAnchorIdx = null;
            patch.activeDrawerFootnoteNum = null;
            patch.activeDrawerAuditId = route.audit;
            patch.activeDrawerParallelId = null;
            patch.activeDrawerParallel = null;
            patch.activeDrawerSelfRefId = null;
            patch.activeDrawerSelfRef = null;
          } else if (route.parallel !== null) {
            const parObj = (st.currentMaamar?.parallels ?? []).find(
              (p) => p.parallel_id === route.parallel,
            );
            if (parObj !== undefined) {
              void ensureAuditsForSection(st.currentMaamar?.section_id);
              st.activeDrawerCit = null;
              st.activeDrawerAnchorIdx = null;
              st.activeDrawerFootnoteNum = null;
              st.activeDrawerAuditId = null;
              st.activeDrawerParallelId = parObj.parallel_id;
              st.activeDrawerParallel = parObj;
              st.activeDrawerSelfRefId = null;
              st.activeDrawerSelfRef = null;
              patch.activeDrawerCit = null;
              patch.activeDrawerAnchorIdx = null;
              patch.activeDrawerFootnoteNum = null;
              patch.activeDrawerAuditId = null;
              patch.activeDrawerParallelId = parObj.parallel_id;
              patch.activeDrawerParallel = parObj;
              patch.activeDrawerSelfRefId = null;
              patch.activeDrawerSelfRef = null;
            } else {
              applyDrawerCloseToPatch(patch);
            }
          } else if (route.selfref !== null) {
            const srObj = (st.currentMaamar?.self_refs ?? []).find(
              (s) => s.self_ref_id === route.selfref,
            );
            if (srObj !== undefined) {
              st.activeDrawerCit = null;
              st.activeDrawerAnchorIdx = null;
              st.activeDrawerFootnoteNum = null;
              st.activeDrawerAuditId = null;
              st.activeDrawerParallelId = null;
              st.activeDrawerParallel = null;
              st.activeDrawerSelfRefId = srObj.self_ref_id;
              st.activeDrawerSelfRef = srObj;
              patch.activeDrawerCit = null;
              patch.activeDrawerAnchorIdx = null;
              patch.activeDrawerFootnoteNum = null;
              patch.activeDrawerAuditId = null;
              patch.activeDrawerParallelId = null;
              patch.activeDrawerParallel = null;
              patch.activeDrawerSelfRefId = srObj.self_ref_id;
              patch.activeDrawerSelfRef = srObj;
            } else {
              applyDrawerCloseToPatch(patch);
            }
          } else {
            applyDrawerCloseToPatch(patch);
          }
        } else if (targetView === "topics") {
          applyDrawerCloseToPatch(patch);
          st.topicSubtab = route.subtab;
          st.topicNodeId = route.nodeId;
          st.topicNodeFromMaamarId = route.fromMaamarId;
          st.topicQuery = route.q;
          st.lastTopicsRoute = { ...route, view: "topics", modal: null };
          if (!st.topicsLoaded) {
            patchAppBridgeSnapshot({
              activeView: "topics",
              visitedViews: st.visitedViews,
              topicSubtab: st.topicSubtab,
              topicNodeId: st.topicNodeId,
              topicNodeFromMaamarId: st.topicNodeFromMaamarId,
              topicQuery: st.topicQuery,
            });
            await ensureTopicsLoaded();
            if (!mounted || navCtx.signal?.aborted === true) return;
          }
          if (st.topicSubtab === "node") {
            void ensureGraphLoaded();
            if (st.topicNodeId?.startsWith("motif:") === true) {
              void ensureCollectiveMotifsLoaded();
            }
          }
          patch.topicSubtab = st.topicSubtab;
          patch.topicNodeId = st.topicNodeId;
          patch.topicNodeFromMaamarId = st.topicNodeFromMaamarId;
          patch.topicQuery = st.topicQuery;
          if (prevView !== "topics" && info?.isInitial !== true) {
            window.scrollTo({ top: 0, behavior: "auto" });
          }
        } else if (targetView === "sources") {
          applyDrawerCloseToPatch(patch);
          const sourcesManifestPath =
            st.manifest?.entrypoints.sources_manifest ??
            "data/indexes/sources_manifest.json";
          const hasSharded = hasDataModule(sourcesManifestPath);
          if (!hasSharded && !st.sourcesLoaded) {
            patchAppBridgeSnapshot({
              activeView: "sources",
              visitedViews: st.visitedViews,
              sourceQuery: route.q,
            });
            await ensureSourcesLoaded();
            if (!mounted || navCtx.signal?.aborted === true) return;
          }
          const validCorpus = hasSharded
            ? route.corpus || "all"
            : route.corpus === "all" ||
                (st.sources?.corpora ?? []).some((c) => c.corpus_id === route.corpus)
              ? route.corpus
              : "all";
          st.sourceCorpusFilter = validCorpus;
          st.sourceQuery = route.q;
          st.lastSourcesRoute = {
            ...route,
            view: "sources",
            corpus: validCorpus,
            modal: null,
          };
          patch.sourceCorpusFilter = st.sourceCorpusFilter;
          patch.sourceQuery = st.sourceQuery;
          if (prevView !== "sources" && info?.isInitial !== true) {
            window.scrollTo({ top: 0, behavior: "auto" });
          }
        } else {
          applyDrawerCloseToPatch(patch);
          if (!st.themesLoaded) {
            patchAppBridgeSnapshot({
              activeView: "themes",
              visitedViews: st.visitedViews,
              focusedThemeId: route.themeId,
            });
            await ensureThemesLoaded();
            if (!mounted || navCtx.signal?.aborted === true) return;
          }
          st.focusedThemeId = route.themeId;
          st.lastThemesRoute = { ...route, view: "themes", modal: null };
          patch.focusedThemeId = st.focusedThemeId;
          if (route.themeId !== null) {
            const themeId = route.themeId;
            requestAnimationFrame(() => {
              document.getElementById(`theme-${themeId}`)?.scrollIntoView({
                behavior:
                  info?.isInitial === true ||
                  navCtx.navigationType === "traverse"
                    ? "auto"
                    : "smooth",
                block: "start",
              });
            });
          } else if (prevView !== "themes" && info?.isInitial !== true) {
            window.scrollTo({ top: 0, behavior: "auto" });
          }
        }

        if (route.modal === "provenance") {
          hideRtPopover();
          if (st.manifest !== null) {
            st.isProvenanceModalOpen = true;
            st.activeModalType = "provenance";
            patch.activeModalType = "provenance";
          }
        } else {
          applyModalCloseToPatch(patch);
        }

        Object.assign(patch, computeStaticLinkPatch());
        patchAppBridgeSnapshot(patch);
        updateDocumentTitle();
      } finally {
        routeTransitionDepth = Math.max(0, routeTransitionDepth - 1);
      }
    };

    registerAppBridgeActions({
      closeActiveModal,
      setStudyHubTab: (tab) => {
        st.studyHubTab = tab;
        patchAppBridgeSnapshot({ studyHubTab: tab });
      },
      setMistakeModalTab: (tab) => {
        st.mistakeModalTab = tab;
        patchAppBridgeSnapshot({ mistakeModalTab: tab });
      },
      setMistakeFilterCategory: (category) => {
        st.mistakeFilterCategory = category;
        patchAppBridgeSnapshot({ mistakeFilterCategory: category });
      },
      setMistakeDraft: (draft) => {
        st.mistakeDraft = draft;
        patchAppBridgeSnapshot({ mistakeDraft: draft });
      },
      setMistakeConfirmClear: (confirm) => {
        st.mistakeConfirmClear = confirm;
        patchAppBridgeSnapshot({ mistakeConfirmClear: confirm });
      },
      navigate: (url, opts) => {
        void router.navigate(url, {
          ...(opts?.replace !== undefined ? { replace: opts.replace } : {}),
          ...(opts?.info !== undefined
            ? { info: opts.info as Record<string, unknown> }
            : {}),
        });
      },
      buildMaamarUrl,
      buildStudyModeUrl: (mode) =>
        router.buildUrl(
          getReaderBaseRoute({
            seg: st.currentSegIndex,
            sub: st.currentSubSegIndex,
            footnote:
              st.activeDrawerFootnoteNum !== null
                ? String(st.activeDrawerFootnoteNum)
                : null,
            audit: st.activeDrawerAuditId,
            parallel: st.activeDrawerParallelId,
            kushya: st.highlightedKushyaId,
            modal: st.isProvenanceModalOpen ? "provenance" : null,
            mode,
            lens: mode === "pure" ? 0 : st.readingLens === 0 && mode === "elucidated" ? 3 : st.readingLens,
            revealed: [],
          }),
        ),
      buildReadingLensUrl: (lens) =>
        router.buildUrl(
          getReaderBaseRoute({
            seg: st.currentSegIndex,
            sub: st.currentSubSegIndex,
            footnote:
              lens >= 2 && st.activeDrawerFootnoteNum !== null
                ? String(st.activeDrawerFootnoteNum)
                : null,
            audit: lens >= 2 ? st.activeDrawerAuditId : null,
            parallel: lens >= 3 ? st.activeDrawerParallelId : null,
            selfref: lens >= 2 ? st.activeDrawerSelfRefId : null,
            kushya: lens >= 2 ? st.highlightedKushyaId : null,
            modal: st.isProvenanceModalOpen ? "provenance" : null,
            mode: "elucidated",
            lens,
            revealed: [],
          }),
        ),
      buildReaderRouteUrl: (overrides) =>
        router.buildUrl(getReaderBaseRoute(overrides)),
      buildTocAxisUrl: (axis) =>
        router.buildUrl(
          getReaderBaseRoute({
            seg: st.currentSegIndex,
            sub: st.currentSubSegIndex,
            footnote:
              st.activeDrawerFootnoteNum !== null
                ? String(st.activeDrawerFootnoteNum)
                : null,
            audit: st.activeDrawerAuditId,
            parallel: st.activeDrawerParallelId,
            selfref: st.activeDrawerSelfRefId,
            kushya: st.highlightedKushyaId,
            revealed: serializeRevealedSet(st.kinyanRevealed),
            modal: st.isProvenanceModalOpen ? "provenance" : null,
            axis,
          }),
        ),
      buildTopicsUrl,
      buildTopicNodeUrl,
      buildSourcesUrl,
      buildThemesUrl,
      buildAuditUrl: (auditId) =>
        router.buildUrl(
          getReaderBaseRoute({
            seg: st.currentSegIndex,
            sub: st.currentSubSegIndex,
            audit: auditId,
            footnote: null,
            parallel: null,
            kushya: st.highlightedKushyaId,
            revealed: serializeRevealedSet(st.kinyanRevealed),
          }),
        ),
      findChainTargetHref,
      openMistakeModal,
      buildCurrentMistakeLocation,
      formatMistakeLocationSummary,
      syncMistakeCountBadge: () => { bumpMistakeRevision(); },
      rerenderActiveViews: () => { bumpStudyRevision(); },
      showToast,
      applyTheme,
      applyDisplayPrefs: applyDisplayPrefsDom,
      closeDisplayPrefs,
      setUiLanguage,
      toggleNikud,
      togglePunct,
      stepFontScale,
      cycleTheme,
      toggleDisplayPrefs,
      toggleFocusMode,
      openPrintModal,
      openShortcutsModal,
      openSearchModal,
      openStudyHubModal,
      toggleMobileControls: () => {
        if (st.isMobileControlsOpen) closeMobileControls();
        else openMobileControls();
      },
      closeMobileControls,
      toggleMobileToc: () => {
        if (st.isMobileTocOpen) closeMobileToc();
        else openMobileToc();
      },
      closeMobileToc,
      openMistakeReportFromTopbar: () => {
        const sel = consumeActiveSelection(getSelectionCtx());
        closeMobileControls();
        if (sel !== null) {
          openMistakeModal({
            tab: "report",
            category: inferCategoryFromContainerType(sel.location.containerType),
            selectedText: sel.selectedText,
            location: sel.location,
          });
        } else {
          openMistakeModal();
        }
      },
      openMistakeReportFromDrawer: () => {
        const sel = consumeActiveSelection(getSelectionCtx());
        const defaults = inferOpenDrawerMistakeDefaults();
        if (defaults !== null) {
          openMistakeModal({
            tab: "report",
            category: defaults.category,
            selectedText: sel !== null ? sel.selectedText : defaults.selectedText,
            location:
              sel !== null
                ? {
                    ...defaults.location,
                    containerType: sel.location.containerType ?? null,
                    charStart: sel.location.charStart ?? null,
                    charEnd: sel.location.charEnd ?? null,
                    occurrenceIndex: sel.location.occurrenceIndex ?? null,
                    occurrenceTotal: sel.location.occurrenceTotal ?? null,
                    prefix: sel.location.prefix ?? null,
                    suffix: sel.location.suffix ?? null,
                  }
                : defaults.location,
          });
        } else if (sel !== null) {
          openMistakeModal({
            tab: "report",
            category: inferCategoryFromContainerType(sel.location.containerType),
            selectedText: sel.selectedText,
            location: sel.location,
          });
        } else {
          openMistakeModal({ tab: "report" });
        }
      },
      setTocAxis: (axis) => {
        st.tocAxis = axis;
        patchAppBridgeSnapshot({ tocAxis: axis });
      },
      setTocQuery: (query, immediate = false) => {
        st.tocQuery = query;
        patchAppBridgeSnapshot({ tocQuery: query });
        if (st.activeView === "reader") {
          if (immediate) flushSearchUrlSync();
          else scheduleSearchUrlSync();
        }
      },
      toggleTocGroupCollapse: (key) => {
        const next = new Set(st.expandedTocGroups);
        if (next.has(key)) next.delete(key);
        else next.add(key);
        st.expandedTocGroups = next;
        patchAppBridgeSnapshot({ expandedTocGroups: next });
      },
      setTopicQuery: (query, immediate = false) => {
        st.topicQuery = query;
        patchAppBridgeSnapshot({ topicQuery: query });
        if (st.activeView === "topics") {
          if (immediate) flushSearchUrlSync();
          else scheduleSearchUrlSync();
        }
      },
      setSourceQuery: (query, immediate = false) => {
        st.sourceQuery = query;
        patchAppBridgeSnapshot({ sourceQuery: query });
        if (st.activeView === "sources") {
          if (immediate) flushSearchUrlSync();
          else scheduleSearchUrlSync();
        }
      },
      ensureGraphAndAllMaamarimForTopics: ensureGraphLoaded,
      ensureGraphForTopics: ensureGraphLoaded,
      ensureCollectiveMotifsForTopics: ensureCollectiveMotifsLoaded,
      setFontFamily: (family) => {
        st.fontFamily = family;
        try {
          localStorage.setItem("sm_font_family", family);
        } catch {
          // ignore
        }
        applyDisplayPrefsDom();
        patchAppBridgeSnapshot({ fontFamily: family });
      },
      setDensity: (density) => {
        st.density = density;
        try {
          localStorage.setItem("sm_density", density);
        } catch {
          // ignore
        }
        applyDisplayPrefsDom();
        patchAppBridgeSnapshot({ density });
      },
      setInlinePref: (pref, enabled) => {
        st[pref] = enabled;
        const keyMap = {
          inlineRt: "sm_inline_rt",
          inlineTypos: "sm_inline_typos",
          quietMarkup: "sm_quiet_markup",
          showInlineSubheadings: "sm_inline_subheadings",
          showPivotBold: "sm_pivot_bold",
        };
        try {
          localStorage.setItem(keyMap[pref], String(enabled));
        } catch {
          // ignore
        }
        applyDisplayPrefsDom();
        patchAppBridgeSnapshot({ [pref]: enabled });
      },
      loadDataModule: loadData,
      getAllDataModuleLoaders,
      prefetchMaamar: (id) => {
        if (st.maamarCache[id] !== undefined) return;
        const entry = st.tocById[id];
        if (entry !== undefined) {
          prefetchMaamarQuery(id, entry.shard_path);
        }
      },
      cacheMaamar: (id, mDoc) => {
        if (st.maamarCache[id] === mDoc) return;
        st.maamarCache[id] = mDoc;
        patchAppBridgeSnapshot({ maamarCache: { ...st.maamarCache } });
      },
      cacheMaamarBatch: (entries) => {
        if (entries.length === 0) return;
        let added = false;
        for (const [id, mDoc] of entries) {
          if (st.maamarCache[id] !== mDoc) {
            st.maamarCache[id] = mDoc;
            added = true;
          }
        }
        if (added) {
          patchAppBridgeSnapshot({ maamarCache: { ...st.maamarCache } });
        }
      },
      applyPrintOptions: (opts: PrintOptions) => {
        const b = document.body;
        b.classList.toggle("print-no-mavo", !opts.includeMavo);
        b.classList.toggle("print-no-glosses", !opts.includeGlosses);
        b.classList.toggle("print-no-hearot", !opts.includeHearot);
        b.classList.toggle("print-no-iyunim", !opts.includeIyunim);
        b.classList.toggle("print-no-notes", !opts.includeNotes);
        b.classList.toggle("print-two-col", opts.twoColumn);
        b.classList.toggle("print-dual-band", opts.dualBand ?? true);
        b.classList.toggle("print-with-qr", opts.includeQr ?? true);
        b.classList.toggle("print-preset-1m", opts.preset === "1m");
        b.classList.toggle("print-preset-5m", opts.preset === "5m");
        closeProvenanceModalState();
        // One-shot print trigger outside React lifecycle; no component teardown hazard.
        // eslint-disable-next-line @eslint-react/web-api-no-leaked-timeout
        setTimeout(() => { window.print(); }, 60);
      },
      toggleLearned: (maamarId) => {
        const nowLearned = toggleMaamarLearned(maamarId);
        if (nowLearned) {
          const doc =
            st.currentMaamar?.maamar_id === maamarId
              ? st.currentMaamar
              : st.maamarCache[maamarId];
          if (doc !== undefined) {
            upsertChazarahCards(generateChazarahCardsForMaamar(doc));
          }
        }
        bumpStudyRevision();
      },
      toggleBookmarkSeg: (sIdx) => {
        const m = st.currentMaamar;
        if (m === null) return;
        const seg = m.segments.find((s) => s.seg_index === sIdx);
        const added = toggleSegmentBookmark({
          maamarId: m.maamar_id,
          segIndex: sIdx,
          titleHe: m.title.header_he,
          snippetHe: stripNikudStr(seg?.source_raw ?? ""),
        });
        bumpStudyRevision();
        const dict = getUiStrings(st.uiLang);
        showToast(added ? dict.bookmarkAddedToast : dict.bookmarkRemovedToast);
      },
      toggleNoteSeg: (sIdx) => {
        const m = st.currentMaamar;
        if (m === null) return;
        const key = `${m.maamar_id}:${String(sIdx)}`;
        const next = new Set(st.openNoteSegs);
        if (next.has(key)) next.delete(key);
        else next.add(key);
        st.openNoteSegs = next;
        patchAppBridgeSnapshot({ openNoteSegs: next });
      },
      saveNoteSeg: (sIdx, text) => {
        const m = st.currentMaamar;
        if (m === null) return;
        saveSegmentNote(m.maamar_id, sIdx, text, m.title.header_he);
        const next = new Set(st.openNoteSegs);
        next.delete(`${m.maamar_id}:${String(sIdx)}`);
        st.openNoteSegs = next;
        patchAppBridgeSnapshot({ openNoteSegs: next });
        bumpStudyRevision();
        showToast(getUiStrings(st.uiLang).noteSavedToast);
      },
      deleteNoteSeg: (sIdx) => {
        const m = st.currentMaamar;
        if (m === null) return;
        saveSegmentNote(m.maamar_id, sIdx, "", "");
        const next = new Set(st.openNoteSegs);
        next.delete(`${m.maamar_id}:${String(sIdx)}`);
        st.openNoteSegs = next;
        patchAppBridgeSnapshot({ openNoteSegs: next });
        bumpStudyRevision();
      },
      cancelNoteSeg: (sIdx) => {
        const m = st.currentMaamar;
        if (m === null) return;
        const next = new Set(st.openNoteSegs);
        next.delete(`${m.maamar_id}:${String(sIdx)}`);
        st.openNoteSegs = next;
        patchAppBridgeSnapshot({ openNoteSegs: next });
      },
      copySegmentWithAttribution,
      addHighlightSeg: (sIdx, text) => {
        const m = st.currentMaamar;
        if (m === null) return;
        addSegmentHighlight(m.maamar_id, sIdx, text);
        bumpStudyRevision();
        showToast(getUiStrings(st.uiLang).highlightAddedToast);
      },
      removeHighlightSeg: (sIdx, text) => {
        const m = st.currentMaamar;
        if (m === null) return;
        removeSegmentHighlight(m.maamar_id, sIdx, text);
        bumpStudyRevision();
      },
      reportMistakeFromSegment: (sIdx) => {
        const m = st.currentMaamar;
        if (m === null) return;
        const sel = consumeActiveSelection(getSelectionCtx());
        const useSel =
          sel !== null &&
          (sel.location.segIndex === undefined ||
            sel.location.segIndex === null ||
            sel.location.segIndex === sIdx);
        openMistakeModal({
          tab: "report",
          ...(useSel
            ? { category: inferCategoryFromContainerType(sel.location.containerType) }
            : {}),
          selectedText: useSel ? sel.selectedText : "",
          location: {
            ...(useSel ? sel.location : {}),
            view: "reader",
            maamarId: m.maamar_id,
            maamarHeaderHe: m.title.header_he,
            segIndex: sIdx,
            urlPath: buildMaamarUrl(m.maamar_id, {
              seg: sIdx,
              sub: useSel ? (sel.location.subIndex ?? null) : null,
            }),
            targetType: useSel ? "selection" : "segment",
          },
        });
      },
      reportMistakeFromParallel: (parallelId) => {
        const m = st.currentMaamar;
        if (m === null) return;
        const parObj = (m.parallels ?? []).find(
          (p) => p.parallel_id === parallelId,
        );
        if (parObj === undefined) return;
        openMistakeModal({
          tab: "report",
          category: "parallel",
          selectedText:
            typeof parObj.target_excerpt_he === "string"
              ? parObj.target_excerpt_he.slice(0, 140).trim()
              : "",
          location: {
            view: "reader",
            maamarId: m.maamar_id,
            maamarHeaderHe: m.title.header_he,
            segIndex: parObj.seg_index,
            urlPath: buildMaamarUrl(m.maamar_id, {
              parallel: parObj.parallel_id,
            }),
            targetType: "parallel",
            targetId: parObj.parallel_id,
            targetRef: formatRefUi(parObj.sefaria_ref, parObj.display_ref_he),
          },
        });
      },
      reportMistakeFromSelection: (sIdx, text) => {
        const m = st.currentMaamar;
        const sel = consumeActiveSelection(getSelectionCtx());
        hideSelectionToolbar();
        if (m === null) return;
        openMistakeModal({
          tab: "report",
          category:
            sel !== null
              ? inferCategoryFromContainerType(sel.location.containerType)
              : "nikud",
          selectedText: sel?.selectedText ?? text,
          location: sel?.location ?? {
            view: "reader",
            maamarId: m.maamar_id,
            maamarHeaderHe: m.title.header_he,
            segIndex: sIdx,
            urlPath: buildMaamarUrl(m.maamar_id, { seg: sIdx }),
            targetType: "selection",
          },
        });
      },
      reportMistakeFromPopover: () => {
        const meta = getActivePopoverMeta();
        if (meta === null) return;
        const category: MistakeCategoryId =
          meta.typoSugg !== ""
            ? "typo"
            : meta.rtText !== ""
              ? "rashei_tevos"
              : "gloss";
        const selectedText =
          meta.glossPhrase !== "" ? meta.glossPhrase : meta.anchorText;
        const targetSnippet =
          meta.typoSugg !== ""
            ? meta.typoSugg
            : meta.rtText !== ""
              ? meta.rtText
              : meta.glossText;
        const targetType =
          meta.typoSugg !== ""
            ? "typo"
            : meta.rtText !== ""
              ? "rashei_tevos"
              : "gloss";
        const targetId = meta.typoId ?? meta.rtId ?? meta.glossId ?? null;
        openMistakeModal({
          tab: "report",
          category,
          selectedText,
          location: {
            segIndex: meta.segIndex ?? st.currentSegIndex,
            targetType,
            targetId,
            targetSnippet,
            urlPath:
              st.currentMaamar !== null
                ? buildMaamarUrl(st.currentMaamar.maamar_id, {
                    seg: meta.segIndex ?? st.currentSegIndex,
                  })
                : window.location.pathname + window.location.search,
          },
        });
      },
      setIyunStreamFilter: (stream) => {
        st.iyunStreamFilter = stream;
        patchAppBridgeSnapshot({ iyunStreamFilter: stream });
      },
      setIyunCourtFilter: (court) => {
        st.iyunCourtFilter = court;
        patchAppBridgeSnapshot({ iyunCourtFilter: court });
      },
      revealKinyanKey: (key) => {
        const nextSet = new Set(st.kinyanRevealed);
        nextSet.add(key);
        void router.navigate(
          getCurrentStateRoute({ revealed: serializeRevealedSet(nextSet) }),
          {
            replace: true,
            info: { source: "reveal", preserveFocus: true },
          },
        );
      },
      setKinyanAllRevealed: (revealAll) => {
        const nextRevealed = new Set<string>();
        if (revealAll && st.currentMaamar !== null) {
          nextRevealed.add("mavo");
          for (const s of st.currentMaamar.segments) {
            nextRevealed.add(`seg-${String(s.seg_index)}`);
          }
        }
        void router.navigate(
          getCurrentStateRoute({ revealed: serializeRevealedSet(nextRevealed) }),
          { info: { source: "reveal", preserveFocus: true } },
        );
      },
      navigateReturnTrail: () => {
        const nextTrail = [...st.returnTrail];
        const item = nextTrail.pop();
        st.returnTrail = nextTrail;
        patchAppBridgeSnapshot({ returnTrail: nextTrail });
        if (item !== undefined) {
          void router.navigate(
            buildMaamarUrl(item.maamarId, {
              seg: item.segIndex,
              sub: item.subIndex,
            }),
            { info: { source: "return-trail" } },
          );
        }
      },
      clearReturnTrail: () => {
        st.returnTrail = [];
        patchAppBridgeSnapshot({ returnTrail: [] });
      },
      stepCitationInDrawer,
      toggleDrawerDock: () => {
        st.isDrawerDocked = !st.isDrawerDocked;
        try {
          localStorage.setItem("sm_drawer_docked", String(st.isDrawerDocked));
        } catch {
          // ignore
        }
        patchAppBridgeSnapshot({ isDrawerDocked: st.isDrawerDocked });
      },
      closeDrawerByNav,
      toggleWordLookupMode: () => {
        st.wordLookupMode = !st.wordLookupMode;
        if (!st.wordLookupMode && st.wordLookupTarget !== null) {
          st.wordLookupTarget = null;
        }
        applyDisplayPrefsDom();
        patchAppBridgeSnapshot({
          wordLookupMode: st.wordLookupMode,
          wordLookupTarget: st.wordLookupTarget,
        });
      },
      openWordLookup: (target) => {
        if (target !== null) {
          hideSelectionToolbar();
          st.wordLookupScrollY = window.scrollY;
        } else {
          st.wordLookupScrollY = null;
        }
        st.wordLookupTarget = target;
        patchAppBridgeSnapshot({ wordLookupTarget: target });
      },
      toggleCompass: () => {
        st.isCompassOpen = !st.isCompassOpen;
        if (st.isCompassOpen) {
          void ensureGraphLoaded();
        }
        patchAppBridgeSnapshot({ isCompassOpen: st.isCompassOpen });
      },
      navigateViaCompass: (maamarId, { direction, seg = null }) => {
        if (maamarId === "" || maamarId === st.currentMaamarId) return;
        const curId = st.currentMaamarId;
        if (curId !== null && curId !== "") {
          const curEntry = st.tocById[curId];
          const histEntry: CompassHistoryEntry = {
            maamarId: curId,
            titleHe: curEntry?.header_he ?? st.currentMaamar?.title.header_he ?? curId,
            ...(curEntry?.year_he !== undefined ? { yearHe: curEntry.year_he } : {}),
          };
          const filtered = st.compassHistory.filter((h) => h.maamarId !== curId);
          st.compassHistory = [...filtered.slice(-7), histEntry];
        }
        st.isCompassOpen = true;
        st.compassTransitionSeq += 1;
        st.compassTransitionDir = direction;
        patchAppBridgeSnapshot({
          isCompassOpen: true,
          compassTransitionSeq: st.compassTransitionSeq,
          compassTransitionDir: st.compassTransitionDir,
          compassHistory: st.compassHistory,
        });
        void router.navigate(buildMaamarUrl(maamarId, { seg }), {
          info: { source: "compass", direction },
        });
      },
      stepCompassBack: () => {
        const prev = st.compassHistory[st.compassHistory.length - 1];
        if (prev === undefined) return;
        st.compassHistory = st.compassHistory.slice(0, -1);
        st.isCompassOpen = true;
        st.compassTransitionSeq += 1;
        st.compassTransitionDir = "back";
        patchAppBridgeSnapshot({
          isCompassOpen: true,
          compassTransitionSeq: st.compassTransitionSeq,
          compassTransitionDir: "back",
          compassHistory: st.compassHistory,
        });
        void router.navigate(buildMaamarUrl(prev.maamarId), {
          info: { source: "compass", direction: "back" },
        });
      },
      toggleBlueprint: () => {
        st.isBlueprintOpen = !st.isBlueprintOpen;
        patchAppBridgeSnapshot({ isBlueprintOpen: st.isBlueprintOpen });
      },
      startGraphTrail: (trail) => {
        if (trail.stops.length === 0) return;
        const firstStop = trail.stops[trail.currentIndex] ?? trail.stops[0];
        st.graphTrail = trail;
        st.isCompassOpen = false;
        patchAppBridgeSnapshot({ graphTrail: trail, isCompassOpen: false });
        if (firstStop !== undefined) {
          void router.navigate(
            buildMaamarUrl(firstStop.maamarId, {
              seg: firstStop.segIndex,
            }),
          );
        }
      },
      stepGraphTrail: (delta) => {
        if (st.graphTrail === null || st.graphTrail.stops.length === 0) return;
        const nextIdx = Math.max(
          0,
          Math.min(
            st.graphTrail.stops.length - 1,
            st.graphTrail.currentIndex + delta,
          ),
        );
        const stop = st.graphTrail.stops[nextIdx];
        if (stop === undefined) return;
        st.graphTrail = { ...st.graphTrail, currentIndex: nextIdx };
        patchAppBridgeSnapshot({ graphTrail: st.graphTrail });
        void router.navigate(
          buildMaamarUrl(stop.maamarId, { seg: stop.segIndex }),
        );
      },
      exitGraphTrail: () => {
        st.graphTrail = null;
        patchAppBridgeSnapshot({ graphTrail: null });
      },
      pinStudyPane: (pane, mode) => {
        const usePopin =
          mode === "popin" ||
          (mode === undefined &&
            typeof window !== "undefined" &&
            window.innerWidth < 1100);
        if (usePopin) {
          const curList = st.inlinePopinSegs[pane.segIndex] ?? [];
          if (!curList.some((p) => p.id === pane.id)) {
            st.inlinePopinSegs = {
              ...st.inlinePopinSegs,
              [pane.segIndex]: [...curList, pane],
            };
            patchAppBridgeSnapshot({
              inlinePopinSegs: { ...st.inlinePopinSegs },
            });
          }
          return;
        }
        const existingIdx = st.pinnedPanes.findIndex((p) => p.id === pane.id);
        if (existingIdx >= 0) {
          st.pinnedPanes = st.pinnedPanes.map((p, idx) =>
            idx === existingIdx ? { ...pane, collapsed: false } : p,
          );
        } else {
          st.pinnedPanes = [...st.pinnedPanes.slice(-3), pane];
        }
        patchAppBridgeSnapshot({ pinnedPanes: [...st.pinnedPanes] });
      },
      toggleCollapseStudyPane: (id) => {
        st.pinnedPanes = st.pinnedPanes.map((p) =>
          p.id === id ? { ...p, collapsed: !p.collapsed } : p,
        );
        patchAppBridgeSnapshot({ pinnedPanes: [...st.pinnedPanes] });
      },
      unpinStudyPane: (id, segIndex) => {
        if (segIndex !== undefined) {
          const curList = st.inlinePopinSegs[segIndex] ?? [];
          st.inlinePopinSegs = {
            ...st.inlinePopinSegs,
            [segIndex]: curList.filter((p) => p.id !== id),
          };
          patchAppBridgeSnapshot({
            inlinePopinSegs: { ...st.inlinePopinSegs },
          });
          return;
        }
        st.pinnedPanes = st.pinnedPanes.filter((p) => p.id !== id);
        patchAppBridgeSnapshot({ pinnedPanes: [...st.pinnedPanes] });
      },
      shareChavrusaLayer: async () => {
        const m = st.currentMaamar;
        const dict = getUiStrings(st.uiLang);
        if (m === null) return;
        const prefix = `${m.maamar_id}:`;
        const items: SharedStandoffAnnotation[] = [];
        for (const [k, hls] of Object.entries(getAllHighlights())) {
          if (!k.startsWith(prefix)) continue;
          const sIdx = Number(k.slice(prefix.length));
          if (!Number.isFinite(sIdx) || sIdx <= 0) continue;
          for (const hl of hls) {
            if (hl.text.trim() !== "") {
              items.push({ segIndex: sIdx, exact: hl.text.trim() });
            }
          }
        }
        for (const [k, noteObj] of Object.entries(getAllNotes())) {
          if (!k.startsWith(prefix)) continue;
          const sIdx = Number(k.slice(prefix.length));
          if (!Number.isFinite(sIdx) || sIdx <= 0 || noteObj.text.trim() === "") {
            continue;
          }
          items.push({
            segIndex: sIdx,
            exact: "",
            note: noteObj.text.trim(),
          });
        }
        if (items.length === 0) {
          showToast(dict.shareLayerEmptyToast);
          return;
        }
        const pack: SharedStandoffPack = {
          maamarId: m.maamar_id,
          titleHe: m.title.header_he,
          items,
        };
        const layerHash = await encodeChavrusaLayerHash(pack);
        const shareUrl =
          window.location.origin +
          buildMaamarUrl(m.maamar_id) +
          layerHash;
        window.history.replaceState(
          window.history.state,
          "",
          window.location.pathname + window.location.search + layerHash,
        );
        st.sharedLayer = pack;
        patchAppBridgeSnapshot({ sharedLayer: pack });
        try {
          await navigator.clipboard.writeText(shareUrl);
        } catch {
          // clipboard may be restricted in headless mode
        }
        showToast(dict.shareLayerCopiedToast);
      },
      importSharedLayer: () => {
        const pack = st.sharedLayer;
        if (pack === null) return;
        const titleHe =
          pack.titleHe ??
          st.tocById[pack.maamarId]?.header_he ??
          pack.maamarId;
        let count = 0;
        for (const ann of pack.items) {
          if (ann.exact !== "") {
            addSegmentHighlight(pack.maamarId, ann.segIndex, ann.exact);
            count += 1;
          }
          if (ann.note !== undefined && ann.note !== "") {
            // Never overwrite the learner's own note: merge Chavrusa text below it.
            const existing =
              getAllNotes()[`${pack.maamarId}:${String(ann.segIndex)}`]?.text.trim() ?? "";
            const chavrusaLine = `חברותא: ${ann.note}`;
            if (existing === "") {
              saveSegmentNote(pack.maamarId, ann.segIndex, chavrusaLine, titleHe);
            } else if (!existing.includes(ann.note)) {
              saveSegmentNote(
                pack.maamarId,
                ann.segIndex,
                `${existing}\n\n${chavrusaLine}`,
                titleHe,
              );
            }
            count += 1;
          }
        }
        st.sharedLayer = null;
        window.history.replaceState(
          window.history.state,
          "",
          window.location.pathname + window.location.search,
        );
        patchAppBridgeSnapshot({ sharedLayer: null });
        bumpStudyRevision();
        showToast(getUiStrings(st.uiLang).sharedLayerImportedToast(count));
      },
      dismissSharedLayer: () => {
        st.sharedLayer = null;
        window.history.replaceState(
          window.history.state,
          "",
          window.location.pathname + window.location.search,
        );
        patchAppBridgeSnapshot({ sharedLayer: null });
      },
    });

    // Apply initial global attributes & theme
    document.documentElement.setAttribute("data-ui-lang", st.uiLang);
    applyTheme(st.theme, false);
    applyDisplayPrefsDom();
    syncTopBarHeight();

    patchAppBridgeSnapshot({
      uiLang: st.uiLang,
      theme: st.theme,
      showNikud: st.showNikud,
      showPunct: st.showPunct,
      fontScale: st.fontScale,
      fontFamily: st.fontFamily,
      density: st.density,
      inlineRt: st.inlineRt,
      inlineTypos: st.inlineTypos,
      quietMarkup: st.quietMarkup,
      showInlineSubheadings: st.showInlineSubheadings,
      showPivotBold: st.showPivotBold,
      focusMode: st.focusMode,
      isDrawerDocked: st.isDrawerDocked,
    });

    // Media query listener for system dark mode
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onMqChange = (e: MediaQueryListEvent): void => {
      let hasExplicit: boolean;
      try {
        const saved = localStorage.getItem("sm_theme");
        hasExplicit = saved === "dark" || saved === "light";
      } catch {
        hasExplicit = false;
      }
      if (!hasExplicit) applyTheme(e.matches ? "dark" : "light", false);
    };
    mq.addEventListener("change", onMqChange);

    // ResizeObserver for topBar height
    const ro =
      typeof ResizeObserver === "function" && topBarRef.current !== null
        ? new ResizeObserver(syncTopBarHeight)
        : null;
    if (ro !== null && topBarRef.current !== null) {
      ro.observe(topBarRef.current);
    }

    // Swipe-to-dismiss bottom sheets
    const drawerSwipe =
      drawerRef.current !== null
        ? attachBottomSheetSwipe(drawerRef.current, {
            scrollEl: drawerBodyRef.current,
            backdropEl: drawerBackdropRef.current,
            handleSelector: ".drawer-header",
            onDismiss: closeDrawerByNav,
          })
        : null;
    const modalSwipe =
      modalCardRef.current !== null
        ? attachBottomSheetSwipe(modalCardRef.current, {
            scrollEl: modalBodyRef.current,
            backdropEl: modalBackdropRef.current,
            handleSelector: ".modal-header",
            onDismiss: closeActiveModal,
          })
        : null;

    // Document & window listeners
    const onPointerDownCapture = (e: globalThis.PointerEvent): void => {
      const target = e.target as Element | null;
      if (
        target?.closest(
          "#btn-open-mistakes, [data-report-seg], [data-report-drawer], [data-report-parallel], #sel-report-mistake",
        ) !== null
      ) {
        rememberPendingSelection(getSelectionCtx());
      }
    };
    document.addEventListener("pointerdown", onPointerDownCapture, true);

    let mouseUpTimerId: ReturnType<typeof setTimeout> | null = null;
    const onMouseUp = (): void => {
      if (mouseUpTimerId !== null) clearTimeout(mouseUpTimerId);
      mouseUpTimerId = setTimeout(() => {
        if (st.activeView !== "reader" || st.currentMaamar === null) return;
        const sel = window.getSelection();
        const text = sel?.toString().trim() ?? "";
        const anchorNode = sel?.anchorNode ?? null;
        const anchorEl =
          anchorNode?.nodeType === 3
            ? anchorNode.parentElement
            : (anchorNode as Element | null);
        const segBlock = anchorEl?.closest<HTMLElement>(
          ".segment-block[data-seg]",
        );
        if (text === "" || text.length < 2 || segBlock === null || segBlock === undefined) {
          hideSelectionToolbar();
          return;
        }
        const sIdx = Number(segBlock.dataset["seg"]);
        if (!Number.isFinite(sIdx) || sIdx <= 0) {
          hideSelectionToolbar();
          return;
        }
        const range = sel?.getRangeAt(0);
        if (range === undefined) {
          hideSelectionToolbar();
          return;
        }
        const rect = range.getBoundingClientRect();
        const estWidth = 260;
        if (st.wordLookupTarget !== null) {
          st.wordLookupTarget = null;
          st.wordLookupScrollY = null;
          patchAppBridgeSnapshot({ wordLookupTarget: null });
        }
        showSelectionToolbar({
          visible: true,
          left: Math.round(
            Math.max(
              12,
              Math.min(
                window.innerWidth - estWidth - 12,
                rect.left + rect.width / 2 - estWidth / 2,
              ),
            ),
          ),
          top: Math.round(Math.max(66, rect.top - 42)),
          segIndex: sIdx,
          selectedText: text,
        });
      }, 10);
    };
    document.addEventListener("mouseup", onMouseUp);

    const onDocClick = (e: globalThis.MouseEvent): void => {
      const target = e.target as Element | null;
      if (target === null || !document.contains(target)) return;
      if (
        st.isDisplayPrefsOpen &&
        target.closest("#display-prefs-popover, #btn-display-prefs") === null
      ) {
        closeDisplayPrefs();
      }
      if (
        target.closest(
          ".rt-abbr, .term-gloss, .text-typo, .seg-gloss-chip, #rt-popover",
        ) === null
      ) {
        hideRtPopover();
      }
      if (
        st.isMobileControlsOpen &&
        target.closest("#toolbar-actions") === null &&
        target.closest("#btn-mobile-controls") === null
      ) {
        closeMobileControls();
      }
      if (
        st.wordLookupTarget !== null &&
        target.closest(
          "#word-lookup-popover, #btn-word-lookup-mode, #sel-word-lookup",
        ) === null
      ) {
        st.wordLookupTarget = null;
        patchAppBridgeSnapshot({ wordLookupTarget: null });
      }
      if (
        (st.activeDrawerCit !== null ||
          st.activeDrawerParallel !== null ||
          st.activeDrawerSelfRef !== null) &&
        st.activeModalType === null &&
        target.closest(
          "#citation-slip, #sliding-pane-stack, #word-lookup-popover, [data-dynasty-popup-root='1'], [data-author-work-popup-root='1'], .dynasty-popup-backdrop, [data-entity-popup-root='1'], .cit-phrase, .cit-sup, .heara-item, .ayen-od-link, .self-ref-link, #modal-card, #modal-backdrop, #display-prefs-popover, #btn-display-prefs",
        ) === null
      ) {
        closeDrawerByNav();
      }
    };
    document.addEventListener("click", onDocClick);

    const onKeyDown = (e: globalThis.KeyboardEvent): void => {
      const target = e.target as Element | null;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openSearchModal();
        return;
      }
      if (target?.matches("input, textarea, select") === true) {
        if (e.key === "Escape") {
          hideRtPopover();
          closeDisplayPrefs();
          hidePreviewPopover();
          hideSelectionToolbar();
          closeMobileToc({ restoreFocus: true });
          closeMobileControls({ restoreFocus: true });
          if (st.activeModalType !== null) closeActiveModal();
        }
        return;
      }
      if (e.key === "/") {
        e.preventDefault();
        if (window.innerWidth <= MOBILE_BREAKPOINT) {
          openMobileToc({ focusTarget: "search" });
        } else {
          document.getElementById("toc-search")?.focus();
        }
      } else if (e.key === "?" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        openShortcutsModal();
      } else if (
        e.key.toLowerCase() === "f" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey
      ) {
        toggleFocusMode();
      } else if (
        e.key.toLowerCase() === "n" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey
      ) {
        toggleNikud();
      } else if (
        e.key.toLowerCase() === "p" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey
      ) {
        togglePunct();
      } else if (
        e.key.toLowerCase() === "t" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey
      ) {
        cycleTheme();
      } else if (
        e.key.toLowerCase() === "l" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey
      ) {
        setUiLanguage(st.uiLang === "he" ? "en" : "he");
      } else if (
        e.key.toLowerCase() === "r" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        st.activeModalType === null
      ) {
        e.preventDefault();
        const sel = consumeActiveSelection(getSelectionCtx());
        if (sel !== null) {
          openMistakeModal({
            tab: "report",
            category: inferCategoryFromContainerType(sel.location.containerType),
            selectedText: sel.selectedText,
            location: sel.location,
          });
        } else {
          openMistakeModal({ tab: "report" });
        }
      } else if (e.key === "[" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        stepCitationInDrawer(-1);
      } else if (e.key === "]" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        stepCitationInDrawer(1);
      } else if (
        (e.key.toLowerCase() === "j" || e.key.toLowerCase() === "k") &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        st.activeView === "reader" &&
        st.currentMaamar !== null
      ) {
        const segs = st.currentMaamar.segments.filter(
          (s) => !(s.discourse_role === "year_header" && s.source_raw.length < 40),
        );
        if (segs.length === 0) return;
        const curIdx = segs.findIndex(
          (s) => s.seg_index === st.currentSegIndex,
        );
        const delta = e.key.toLowerCase() === "j" ? 1 : -1;
        const nextIdx =
          curIdx < 0 ? 0 : Math.max(0, Math.min(segs.length - 1, curIdx + delta));
        const targetSeg = segs[nextIdx];
        if (targetSeg !== undefined) {
          document
            .getElementById(`seg-${String(targetSeg.seg_index)}`)
            ?.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      } else if (
        e.shiftKey &&
        (e.key === "ArrowLeft" || e.key === "ArrowRight") &&
        st.activeView === "reader" &&
        st.currentMaamarId !== null
      ) {
        const idx = st.tocIndexById[st.currentMaamarId];
        if (idx !== undefined) {
          const delta = e.key === "ArrowLeft" ? 1 : -1;
          const target = st.flatTocList[idx + delta];
          if (target !== undefined) {
            e.preventDefault();
            void router.navigate(buildMaamarUrl(target.maamar_id));
          }
        }
      } else if (
        e.key.toLowerCase() === "v" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        st.studyMode === "kinyan" &&
        st.currentMaamar !== null
      ) {
        const nextSeg = st.currentMaamar.segments.find(
          (s) =>
            !(s.discourse_role === "year_header" && s.source_raw.length < 40) &&
            !st.kinyanRevealed.has(`seg-${String(s.seg_index)}`),
        );
        if (nextSeg !== undefined) {
          const nextRevealed = new Set(st.kinyanRevealed);
          nextRevealed.add(`seg-${String(nextSeg.seg_index)}`);
          void router.navigate(
            getCurrentStateRoute({
              revealed: serializeRevealedSet(nextRevealed),
            }),
            { info: { source: "reveal", preserveFocus: true } },
          );
        }
      } else if (e.key === "Escape") {
        hideRtPopover();
        closeDisplayPrefs();
        hidePreviewPopover();
        hideSelectionToolbar();
        if (st.wordLookupTarget !== null) {
          st.wordLookupTarget = null;
          patchAppBridgeSnapshot({ wordLookupTarget: null });
          return;
        }
        if (popTransientPopupIfAny()) {
          return;
        }
        closeMobileToc({ restoreFocus: true });
        closeMobileControls({ restoreFocus: true });
        if (st.isProvenanceModalOpen || st.activeModalType !== null) {
          closeActiveModal();
        } else if (
          st.activeDrawerCit !== null ||
          st.activeDrawerAuditId !== null ||
          st.activeDrawerParallelId !== null ||
          st.activeDrawerSelfRefId !== null
        ) {
          if (!popNestedSlipIfAny()) {
            closeDrawerByNav();
          }
        } else if (st.isCompassOpen) {
          st.isCompassOpen = false;
          patchAppBridgeSnapshot({ isCompassOpen: false });
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);

    const onScroll = (): void => {
      const popScrollY = getActivePopoverScrollY();
      if (popScrollY === null || Math.abs(window.scrollY - popScrollY) > 4) {
        hideRtPopover();
      }
      const selScrollY = getSelectionToolbarScrollY();
      if (selScrollY !== null && Math.abs(window.scrollY - selScrollY) > 60) {
        hideSelectionToolbar();
      }
      if (
        st.wordLookupTarget !== null &&
        st.wordLookupScrollY !== null &&
        Math.abs(window.scrollY - st.wordLookupScrollY) > 60
      ) {
        st.wordLookupTarget = null;
        st.wordLookupScrollY = null;
        patchAppBridgeSnapshot({ wordLookupTarget: null });
      }
      hidePreviewPopover();

      // Reading progress fill update without triggering React re-renders on scroll
      if (st.activeView === "reader" && progressRafId === null) {
        progressRafId = requestAnimationFrame(() => {
          progressRafId = null;
          const fill = document.getElementById("reading-progress-fill");
          const sheet = document.getElementById("sefer-sheet");
          if (fill !== null && sheet !== null && st.activeView === "reader") {
            const rect = sheet.getBoundingClientRect();
            const total = Math.max(1, sheet.offsetHeight - window.innerHeight * 0.55);
            const scrolled = Math.max(0, -rect.top + 80);
            const pct = Math.min(100, Math.max(0, Math.round((scrolled / total) * 100)));
            if (pct !== lastProgressPct) {
              lastProgressPct = pct;
              fill.style.width = `${String(pct)}%`;
            }
          }
        });
      }

      if (
        st.activeView !== "reader" ||
        st.currentMaamar === null ||
        routeTransitionDepth > 0 ||
        performance.now() < suppressScrollSpyUntil
      ) {
        return;
      }
      if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
      scrollSpyTimer = setTimeout(() => {
        if (
          st.activeView !== "reader" ||
          st.currentMaamar === null ||
          routeTransitionDepth > 0 ||
          performance.now() < suppressScrollSpyUntil
        ) {
          return;
        }
        const { seg, sub } = detectVisibleReaderPosition();
        if (seg !== st.currentSegIndex || sub !== st.currentSubSegIndex) {
          router.syncScrollRoute(() => getCurrentStateRoute({ seg, sub }));
        }
      }, 180);
    };
    window.addEventListener("scroll", onScroll, { passive: true });

    const onResize = (): void => {
      hideRtPopover();
      syncTopBarHeight();
      const w = window.innerWidth;
      const nextMobile = w <= MOBILE_BREAKPOINT;
      const nextDock = w >= DESKTOP_DOCK_BREAKPOINT;
      setViewportFlags((prev) =>
        prev.isMobileViewport === nextMobile &&
        prev.isDesktopDockViewport === nextDock
          ? prev
          : { isMobileViewport: nextMobile, isDesktopDockViewport: nextDock },
      );
      if (!nextMobile) {
        closeMobileToc();
        closeMobileControls();
      }
    };
    window.addEventListener("resize", onResize, { passive: true });

    const onStorage = (e: StorageEvent): void => {
      if (
        e.key === "sm_learned_v1" ||
        e.key === "sm_bookmarks_v1" ||
        e.key === "sm_notes_v1" ||
        e.key === "sm_highlights_v1" ||
        e.key === "sm_chazarah_v1" ||
        e.key === "sm_study_table_v1"
      ) {
        bumpStudyRevision();
      } else if (e.key === "sm_mistakes_v1") {
        bumpMistakeRevision();
      }
    };
    window.addEventListener("storage", onStorage);

    if ("serviceWorker" in navigator && import.meta.env.PROD) {
      try {
        const swUrl = resolveHashedUrl(REGISTERED_STATIC_URLS.serviceWorker);
        void navigator.serviceWorker.register(swUrl, { scope: "/" }).catch(() => undefined);
      } catch {
        // Skip SW registration if embedded URL hashes are absent
      }
    }

    const syncHashLayer = (): void => {
      if (!window.location.hash.startsWith("#layer=")) return;
      void decodeChavrusaLayerHash(window.location.hash).then((pack) => {
        if (!mounted || pack === null) return;
        st.sharedLayer = pack;
        patchAppBridgeSnapshot({ sharedLayer: pack });
      });
    };
    window.addEventListener("hashchange", syncHashLayer);
    syncHashLayer();

    const isMounted = (): boolean => mounted;

    // Bootstrap core manifest + ToC first, then start router immediately;
    // heavy secondary indexes load lazily on demand (themes + graph warm in background).
    void (async () => {
      try {
        const [manifest, toc] = await Promise.all([
          fetchManifest(),
          fetchToc(),
        ]);
        if (!isMounted()) return;
        st.manifest = manifest;
        st.toc = toc;

        for (const vol of toc.volumes) {
          for (const sec of vol.sections) {
            for (const yr of sec.years) {
              for (const m of yr.maamarim) {
                const enriched: TocEntry = {
                  ...m,
                  volume_title_he: vol.title_he,
                  section_id: sec.section_id,
                  section_title_he: sec.title_he,
                  year_he: yr.year_he,
                  year_numeric: yr.year_numeric,
                  ...(yr.historical_era !== undefined
                    ? { historical_era: yr.historical_era }
                    : {}),
                  ...(yr.era_label_he !== undefined
                    ? { era_label_he: yr.era_label_he }
                    : {}),
                };
                const idx = st.flatTocList.length;
                st.flatTocList.push(enriched);
                st.tocById[m.maamar_id] = enriched;
                st.tocIndexById[m.maamar_id] = idx;
              }
            }
          }
        }

        patchAppBridgeSnapshot({
          manifest,
          toc,
          flatTocList: st.flatTocList,
          tocById: st.tocById,
          tocIndexById: st.tocIndexById,
        });

        // Warm lightweight reader metadata (Related Themes + Lineage Triad) non-blockingly.
        void ensureThemesLoaded();
        void ensureGraphLoaded();

        // Canonicalize legacy hash URLs
        router.canonicalizeLegacyHash((id) => st.tocById[id] !== undefined);
        await router.start((route, ctx) => applyRoute(route, ctx));
      } catch (err) {
        if (isMounted()) {
          patchAppBridgeSnapshot({
            corpusError: err instanceof Error ? err.message : String(err),
          });
        }
      }
    })();

    return () => {
      mounted = false;
      clearPendingSelection();
      if (toastTimer !== undefined) clearTimeout(toastTimer);
      if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
      if (adjPrefetchTimer !== undefined) clearTimeout(adjPrefetchTimer);
      if (progressRafId !== null) cancelAnimationFrame(progressRafId);
      router.router.stop();
      ro?.disconnect();
      mq.removeEventListener("change", onMqChange);
      drawerSwipe?.destroy();
      modalSwipe?.destroy();
      document.removeEventListener("pointerdown", onPointerDownCapture, true);
      document.removeEventListener("mouseup", onMouseUp);
      if (mouseUpTimerId !== null) clearTimeout(mouseUpTimerId);
      document.removeEventListener("click", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("hashchange", syncHashLayer);
    };
  }, [router]);

  // Derive shell overlay/dock/a11y flags cleanly
  const { isMobileViewport, isDesktopDockViewport } = viewportFlags;

  const drawerOpen = auditId !== null;
  const drawerDocked =
    drawerOpen &&
    isDrawerDockedPref &&
    isDesktopDockViewport &&
    activeView === "reader";
  const drawerBackdropHidden = !drawerOpen || drawerDocked;
  const modalOpen = activeModalType !== null;
  const tocBackdropHidden = !(isMobileViewport && isMobileTocOpen);

  useEffect(() => {
    const bodyLocked =
      (isMobileViewport && isMobileTocOpen) ||
      (drawerOpen && !drawerDocked) ||
      modalOpen;
    document.body.classList.toggle("overlay-open", bodyLocked);

    const sidebar = tocSidebarRef.current;
    if (sidebar !== null) {
      if (isMobileViewport) {
        sidebar.inert = !isMobileTocOpen;
        sidebar.setAttribute("aria-hidden", String(!isMobileTocOpen));
        if (isMobileTocOpen) {
          sidebar.setAttribute("role", "dialog");
          sidebar.setAttribute("aria-modal", "true");
        } else {
          sidebar.removeAttribute("role");
          sidebar.removeAttribute("aria-modal");
        }
      } else {
        sidebar.inert = false;
        sidebar.removeAttribute("aria-hidden");
        sidebar.removeAttribute("role");
        sidebar.removeAttribute("aria-modal");
      }
    }
  }, [
    isMobileViewport,
    isMobileTocOpen,
    drawerOpen,
    drawerDocked,
    modalOpen,
  ]);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  let drawerTitle = "עיין בפנים";
  if (cit !== null) {
    const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);
    drawerTitle = dict.drawerCitTitle(refUi);
  } else if (par !== null) {
    drawerTitle = dict.drawerParTitle(seferTitleUi(par.target_work.sefer_he));
  } else if (auditId !== null) {
    drawerTitle = dict.drawerAuditTitle;
  } else if (sr !== null) {
    drawerTitle = dict.selfRefDrawerTitle(
      sr.display_ref_he ?? sr.target_unit_ref ?? "",
    );
  }

  const modalTitleMap: Record<NonNullable<ModalType>, string> = {
    provenance: dict.modalHeading,
    search: dict.searchModalTitle,
    print: dict.printModalTitle,
    study: dict.studyHubTitle,
    shortcuts: dict.shortcutsModalTitle,
    mistakes: dict.mistakesModalTitle,
  };
  const modalHeading =
    activeModalType !== null ? modalTitleMap[activeModalType] : dict.modalHeading;

  // Bind callbacks cleanly via appBridge actions helper
  return (
    <>
      <header
        className={`top-bar no-print${isTopBarHidden ? " is-scroll-hidden" : ""}`}
        data-scroll-hidden={isTopBarHidden ? "true" : undefined}
        ref={topBarRef}
        onFocusCapture={revealTopBar}
      >
        <TopBar />
      </header>

      <div
        id="toc-backdrop"
        role="presentation"
        className={`toc-backdrop no-print${tocBackdropHidden ? " hidden" : ""}`}
        onClick={() => {
          const st = ctrlRef.current;
          if (st !== null) {
            const wasOpen = st.isMobileTocOpen;
            st.isMobileTocOpen = false;
            patchAppBridgeSnapshot({ isMobileTocOpen: false });
            if (wasOpen) {
              const btn = document.getElementById("btn-mobile-toc");
              if (btn !== null && btn.offsetParent !== null) btn.focus();
            }
          }
        }}
      />

      <div
        className={`workspace${drawerDocked ? " drawer-docked" : ""}`}
        id="workspace"
        data-active-view={activeView}
        data-focus={String(focusMode)}
      >
        <aside
          id="toc-sidebar"
          ref={tocSidebarRef}
          className={`toc-sidebar no-print${isMobileTocOpen ? " open" : ""}`}
          aria-label={dict.mobileTocTitle}
        >
          <TocSidebar />
        </aside>

        <div
          id="view-reader"
          className={`view-panel${activeView === "reader" ? " active" : ""}`}
        >
          {(activeView === "reader" || visitedViews.reader) && (
            <ErrorBoundary uiLang={uiLang} resetKey={`reader:${activeView}`}>
              <SeferReader />
            </ErrorBoundary>
          )}
        </div>

        <div
          id="view-topics"
          className={`view-panel${activeView === "topics" ? " active" : ""}`}
        >
          {(activeView === "topics" || visitedViews.topics) && (
            <div className="index-page-container">
              <ErrorBoundary uiLang={uiLang} resetKey={`topics:${activeView}`}>
                <TopicsView />
              </ErrorBoundary>
            </div>
          )}
        </div>

        <div
          id="view-sources"
          className={`view-panel${activeView === "sources" ? " active" : ""}`}
        >
          {(activeView === "sources" || visitedViews.sources) && (
            <div className="index-page-container">
              <ErrorBoundary uiLang={uiLang} resetKey={`sources:${activeView}`}>
                <SourcesView />
              </ErrorBoundary>
            </div>
          )}
        </div>

        <div
          id="view-themes"
          className={`view-panel${activeView === "themes" ? " active" : ""}`}
        >
          {(activeView === "themes" || visitedViews.themes) && (
            <div className="index-page-container">
              <ErrorBoundary uiLang={uiLang} resetKey={`themes:${activeView}`}>
                <ThemesView />
              </ErrorBoundary>
            </div>
          )}
        </div>
      </div>

      <div
        id="drawer-backdrop"
        role="presentation"
        ref={drawerBackdropRef}
        className={`drawer-backdrop no-print${drawerBackdropHidden ? " hidden" : ""}`}
        onClick={() => actions.closeDrawerByNav?.()}
      />

      <aside
        id="source-drawer"
        ref={drawerRef}
        className={`source-drawer no-print${drawerOpen ? "" : " hidden"}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawer-title"
        aria-label={dict.drawerAria}
        dir={dir}
      >
        <div className="drawer-header" dir={dir}>
          <h3 id="drawer-title" dir={dir}>
            {drawerTitle}
          </h3>
          <div className="drawer-header-actions">
            <button
              type="button"
              id="btn-drawer-prev-cit"
              className="icon-btn hidden"
              title={dict.prevCitTitle}
              aria-label={dict.prevCitTitle}
              dir={dir}
              onClick={() => actions.stepCitationInDrawer?.(-1)}
            >
              <ChevronStartIcon size={16} />
            </button>
            <button
              type="button"
              id="btn-drawer-next-cit"
              className="icon-btn hidden"
              title={dict.nextCitTitle}
              aria-label={dict.nextCitTitle}
              dir={dir}
              onClick={() => actions.stepCitationInDrawer?.(1)}
            >
              <ChevronEndIcon size={16} />
            </button>
            <button
              type="button"
              id="btn-drawer-dock"
              className={`icon-btn dock-only-btn${isDrawerDockedPref ? " active" : ""}`}
              aria-pressed={isDrawerDockedPref}
              title={dict.dockDrawerTitle}
              aria-label={dict.dockDrawerTitle}
              dir={dir}
              onClick={() => actions.toggleDrawerDock?.()}
            >
              <PinBesideIcon size={16} />
            </button>
            <button
              type="button"
              id="btn-close-drawer"
              className="icon-btn"
              aria-label={dict.closeAria}
              dir={dir}
              onClick={() => actions.closeDrawerByNav?.()}
            >
              <CloseIcon size={16} />
            </button>
          </div>
        </div>
        <div
          id="drawer-body"
          role="presentation"
          ref={drawerBodyRef}
          className="drawer-body"
          onClick={(e) => {
            const target = e.target as Element | null;
            if (target?.closest("[data-report-drawer]") !== null) {
              actions.openMistakeReportFromDrawer?.();
            }
          }}
        >
          <SourceDrawerRoot />
        </div>
      </aside>

      <div
        id="modal-backdrop"
        role="presentation"
        ref={modalBackdropRef}
        className={`modal-backdrop no-print${modalOpen ? "" : " hidden"}`}
        onClick={(e) => {
          if (e.target === e.currentTarget) {
            actions.closeActiveModal?.();
          }
        }}
      >
        <div
          id="modal-card"
          ref={modalCardRef}
          className="modal-card"
          role="dialog"
          aria-modal="true"
          aria-labelledby="modal-heading"
        >
          <div className="modal-header" dir={dir}>
            <h3 id="modal-heading" dir={dir}>
              {modalHeading}
            </h3>
            <button
              type="button"
              id="btn-close-modal"
              className="icon-btn"
              aria-label={dict.closeAria}
              dir={dir}
              onClick={() => actions.closeActiveModal?.()}
            >
              <CloseIcon size={16} />
            </button>
          </div>
          <div
            id="modal-body"
            role="presentation"
            ref={modalBodyRef}
            className="modal-body"
            onClick={(e) => {
              const target = e.target as Element | null;
              if (
                target?.closest(
                  "[data-search-jump], [data-study-jump], [data-mistake-jump]",
                ) !== null
              ) {
                const st = ctrlRef.current;
                if (st !== null) {
                  st.isProvenanceModalOpen = false;
                  st.activeModalType = null;
                  patchAppBridgeSnapshot({ activeModalType: null });
                }
              }
            }}
          >
            <ModalRoot />
          </div>
        </div>
      </div>

      <DisplayPrefsPopover />

      <GlobalEntityPopupHost />

      <ToastBanner />
    </>
  );
}
