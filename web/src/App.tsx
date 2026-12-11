import { useEffect, useRef, useState, type ReactNode } from "react";
import { attachBottomSheetSwipe } from "../bottom-sheet.js";
import {
  getMistakeCount,
  getMistakes,
  type MistakeCategoryId,
  type MistakeLocation,
} from "../mistake-store.js";
import {
  createRouter,
  parseRevealedParam,
  serializeRevealedSet,
  type ParsedRoute,
  type RouteContext,
  type RouteInput,
} from "../router.js";
import {
  getLastRead,
  setLastRead,
  toggleMaamarLearned,
  toggleSegmentBookmark,
  saveSegmentNote,
  addSegmentHighlight,
  removeSegmentHighlight,
} from "../study-store.js";
import {
  formatRefUi,
  getNumberedCitations,
  inferAuditSectionFromId,
  resolveCitationParam,
} from "../ui-helpers.js";
import { DisplayPrefsPopover } from "./components/common/DisplayPrefsPopover.tsx";
import { ToastBanner } from "./components/common/ToastBanner.tsx";
import { SourceDrawerRoot } from "./components/drawer/SourceDrawerRoot.tsx";
import { TopBar } from "./components/layout/TopBar.tsx";
import { ModalRoot } from "./components/modals/ModalRoot.tsx";
import { SeferReader } from "./components/reader/SeferReader.tsx";
import { TocSidebar } from "./components/toc/TocSidebar.tsx";
import { SourcesView } from "./components/views/SourcesView.tsx";
import { ThemesView } from "./components/views/ThemesView.tsx";
import { TopicsView } from "./components/views/TopicsView.tsx";
import { getUiDir, getUiStrings, seferTitleUi } from "./i18n/strings.ts";
import {
  getActivePopoverMeta,
  getActivePopoverScrollY,
  hidePreviewPopover,
  hideRtPopover,
  hideSelectionToolbar,
  showSelectionToolbar,
} from "./reader/popoverStore.ts";
import {
  clearPendingSelection,
  consumeActiveSelection,
  inferCategoryFromContainerType,
  rememberPendingSelection,
  type SelectionCaptureContext,
} from "./reader/selectionCapture.ts";
import {
  bumpMistakeRevision,
  bumpStudyRevision,
  getAppBridgeActions,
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
  Density,
  FontFamily,
  GraphDocument,
  Maamar,
  Manifest,
  MistakeModalTab,
  ModalType,
  Parallel,
  ReturnTrailEntry,
  SelfRef,
  SourcesDocument,
  StudyHubTab,
  StudyMode,
  Theme,
  ThemesDocument,
  TocAxis,
  TocDocument,
  TocEntry,
  TopicsDocument,
  TopicSubtab,
  UiLang,
  UnresolvedEntry,
} from "./types/corpus.ts";
import {
  intToGematria,
  isSourceTextUnavailable,
  stripNikudStr,
} from "./utils/format.ts";

const MOBILE_BREAKPOINT = 980;
const DESKTOP_DOCK_BREAKPOINT = 1280;

const THEME_COLORS: Readonly<Record<Theme, string>> = {
  light: "#f6f1e7",
  sepia: "#f2e7d3",
  dark: "#1b1916",
};

const DATA_MODULES = import.meta.glob("/data/**/*.json", { import: "default" });

async function loadData<T = unknown>(relPath: string): Promise<T> {
  const clean = relPath.replace(/^\/+/, "");
  const key = `/${clean}`;
  const loader = DATA_MODULES[key];
  if (loader === undefined) {
    throw new Error(`Missing data module: ${key}`);
  }
  return (await loader()) as T;
}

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

interface AuditShardIndexDoc {
  readonly files?: readonly string[];
  readonly shards?: Readonly<Record<string, unknown>>;
  readonly audits?: readonly AuditEntry[];
}

interface UnresolvedDoc {
  readonly entries?: readonly UnresolvedEntry[];
}

interface ControllerState {
  uiLang: UiLang;
  theme: Theme;
  activeView: ActiveView;
  tocAxis: TocAxis;
  tocQuery: string;
  studyMode: StudyMode;
  showNikud: boolean;
  showPunct: boolean;
  fontScale: number;
  fontFamily: FontFamily;
  density: Density;
  inlineRt: boolean;
  inlineTypos: boolean;
  quietMarkup: boolean;
  focusMode: boolean;
  isDrawerDocked: boolean;

  manifest: Manifest | null;
  toc: TocDocument | null;
  topics: TopicsDocument | null;
  sources: SourcesDocument | null;
  themes: ThemesDocument | null;
  graph: GraphDocument | null;
  graphReady: Promise<void>;
  collectiveMotifs: CollectiveMotifsDocument | null;
  collectiveMotifsById: Record<string, CollectiveMotif>;
  collectiveMotifsReady: Promise<void>;

  auditsById: Record<string, AuditEntry>;
  auditShardIndex: AuditShardIndexDoc | null;
  auditShardPromises: Map<string, Promise<void>>;
  auditShardsLoaded: Set<string>;
  auditsReady: Promise<void>;

  unresolvedById: Record<string, UnresolvedEntry>;
  unresolvedByCitId: Record<string, UnresolvedEntry>;
  unresolvedBySourceKey: Record<string, UnresolvedEntry[]>;
  unresolvedReady: Promise<void>;

  flatTocList: TocEntry[];
  tocById: Record<string, TocEntry>;
  maamarCache: Record<string, Maamar>;
  collapsedTocGroups: Set<string>;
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

function detectVisibleReaderPosition(): {
  readonly seg: number | null;
  readonly sub: number | null;
} {
  if (window.scrollY < 90) return { seg: null, sub: null };
  const segBlocks = Array.from(
    document.querySelectorAll<HTMLElement>("#sefer-sheet .segment-block[data-seg]"),
  );
  if (segBlocks.length === 0) return { seg: null, sub: null };

  const topBarH =
    document.querySelector(".top-bar")?.getBoundingClientRect().height ?? 60;
  const readingLine = Math.round(topBarH + 48);

  let activeBlock: HTMLElement | null = null;
  for (const block of segBlocks) {
    if (block.getBoundingClientRect().top <= readingLine) {
      activeBlock = block;
    } else {
      break;
    }
  }
  if (activeBlock === null) return { seg: null, sub: null };

  const segParsed = Number(activeBlock.dataset["seg"]);
  const segNum = Number.isFinite(segParsed) && segParsed > 0 ? segParsed : null;
  if (segNum === null) return { seg: null, sub: null };

  const subBlocks = Array.from(
    activeBlock.querySelectorAll<HTMLElement>(".sub-segment-block[data-sub]"),
  );
  let subNum: number | null = null;
  if (subBlocks.length > 0) {
    let activeSub = subBlocks[0];
    for (const sb of subBlocks) {
      if (sb.getBoundingClientRect().top <= readingLine) {
        activeSub = sb;
      } else {
        break;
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
  const focusMode = useAppSelector((s) => s.focusMode);
  const isDrawerDockedPref = useAppSelector((s) => s.isDrawerDocked);
  const activeModalType = useAppSelector((s) => s.activeModalType);
  const isDisplayPrefsOpen = useAppSelector((s) => s.isDisplayPrefsOpen);
  const isMobileTocOpen = useAppSelector((s) => s.isMobileTocOpen);

  const cit = useAppSelector((s) => s.activeDrawerCit);
  const par = useAppSelector((s) => s.activeDrawerParallel);
  const auditId = useAppSelector((s) => s.activeDrawerAuditId);
  const sr = useAppSelector((s) => s.activeDrawerSelfRef);

  const [loadingMaamarHeaderHe, setLoadingMaamarHeaderHe] = useState<
    string | null
  >(null);
  const [corpusError, setCorpusError] = useState<string | null>(null);
  const [viewportWidth, setViewportWidth] = useState<number>(() =>
    typeof window !== "undefined" ? window.innerWidth : 1280,
  );

  const topBarRef = useRef<HTMLElement | null>(null);
  const tocSidebarRef = useRef<HTMLElement | null>(null);
  const drawerRef = useRef<HTMLElement | null>(null);
  const drawerBackdropRef = useRef<HTMLDivElement | null>(null);
  const drawerBodyRef = useRef<HTMLDivElement | null>(null);
  const modalBackdropRef = useRef<HTMLDivElement | null>(null);
  const modalCardRef = useRef<HTMLDivElement | null>(null);
  const modalBodyRef = useRef<HTMLDivElement | null>(null);

  const ctrlRef = useRef<ControllerState | null>(null);

  useEffect(() => {
    const basePath = import.meta.env.BASE_URL.replace(/\/+$/, "");
    const router = createRouter({ basePath });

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
      tocAxis: "parsha",
      tocQuery: "",
      studyMode: "elucidated",
      showNikud: readSavedBool("sm_show_nikud", true),
      showPunct: readSavedBool("sm_show_punct", true),
      fontScale: readSavedFontScale(),
      fontFamily: readSavedEnum("sm_font_family", ["sbl", "david", "frank"], "sbl"),
      density: readSavedEnum(
        "sm_density",
        ["compact", "standard", "spacious"],
        "standard",
      ),
      inlineRt: readSavedBool("sm_inline_rt", false),
      inlineTypos: readSavedBool("sm_inline_typos", false),
      quietMarkup: readSavedBool("sm_quiet_markup", false),
      focusMode: readSavedBool("sm_focus_mode", false),
      isDrawerDocked: readSavedBool("sm_drawer_docked", false),

      manifest: null,
      toc: null,
      topics: null,
      sources: null,
      themes: null,
      graph: null,
      graphReady: Promise.resolve(),
      collectiveMotifs: null,
      collectiveMotifsById: {},
      collectiveMotifsReady: Promise.resolve(),

      auditsById: {},
      auditShardIndex: null,
      auditShardPromises: new Map(),
      auditShardsLoaded: new Set(),
      auditsReady: Promise.resolve(),

      unresolvedById: {},
      unresolvedByCitId: {},
      unresolvedBySourceKey: {},
      unresolvedReady: Promise.resolve(),

      flatTocList: [],
      tocById: {},
      maamarCache: {},
      collapsedTocGroups: new Set(),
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
    let searchNavTimer: ReturnType<typeof setTimeout> | undefined;
    let scrollSpyTimer: ReturnType<typeof setTimeout> | undefined;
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
            ? st.themes?.themes.find((x) => x.theme_id === st.focusedThemeId)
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
      document.documentElement.style.setProperty("--topbar-h", `${String(h)}px`);
    };

    const syncStaticLinkHrefs = (): void => {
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
      patchAppBridgeSnapshot({
        mainTabHrefs: {
          reader: readerHref,
          topics: topicsHref,
          sources: sourcesHref,
          themes: themesHref,
        },
        provenanceHref,
      });
    };

    const setUiLanguage = (lang: UiLang): void => {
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
      const wasOpen = st.isMobileTocOpen;
      st.isMobileTocOpen = false;
      patchAppBridgeSnapshot({ isMobileTocOpen: false });
      if (opts.restoreFocus === true && wasOpen) {
        const btn = document.getElementById("btn-mobile-toc");
        if (btn !== null && btn.offsetParent !== null) btn.focus();
      }
    };

    const closeMobileControls = (
      opts: { readonly restoreFocus?: boolean } = {},
    ): void => {
      const wasOpen = st.isMobileControlsOpen;
      st.isMobileControlsOpen = false;
      patchAppBridgeSnapshot({ isMobileControlsOpen: false });
      if (opts.restoreFocus === true && wasOpen) {
        const btn = document.getElementById("btn-mobile-controls");
        if (btn !== null && btn.offsetParent !== null) btn.focus();
      }
    };

    const openMobileToc = (
      opts: { readonly focusTarget?: "close" | "search" } = {},
    ): void => {
      closeMobileControls();
      st.isMobileTocOpen = true;
      patchAppBridgeSnapshot({ isMobileTocOpen: true });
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
      st.isMobileControlsOpen = true;
      patchAppBridgeSnapshot({ isMobileControlsOpen: true });
    };

    const closeDisplayPrefs = (): void => {
      st.isDisplayPrefsOpen = false;
      patchAppBridgeSnapshot({ isDisplayPrefsOpen: false });
    };

    const toggleDisplayPrefs = (): void => {
      st.isDisplayPrefsOpen = !st.isDisplayPrefsOpen;
      patchAppBridgeSnapshot({ isDisplayPrefsOpen: st.isDisplayPrefsOpen });
    };

    const scheduleSearchUrlSync = (): void => {
      if (searchNavTimer !== undefined) clearTimeout(searchNavTimer);
      searchNavTimer = setTimeout(() => {
        void router.navigate(getCurrentStateRoute(), {
          replace: true,
          info: { source: "search-input", preserveFocus: true },
        });
      }, 150);
    };

    const flushSearchUrlSync = (): void => {
      if (searchNavTimer !== undefined) clearTimeout(searchNavTimer);
      void router.navigate(getCurrentStateRoute(), {
        replace: true,
        info: { source: "search-input", preserveFocus: true },
      });
    };

    const ensureAuditsForSection = async (
      sectionId: string | undefined | null,
    ): Promise<void> => {
      await st.auditsReady;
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
      const p = loadData<AuditShardIndexDoc>(relPath)
        .then((audDoc) => {
          for (const a of audDoc.audits ?? []) {
            st.auditsById[a.audit_id] = a;
          }
          st.auditShardsLoaded.add(secKey);
          patchAppBridgeSnapshot({ auditsById: { ...st.auditsById } });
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
      await st.auditsReady;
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

    const ensureAllMaamarimLoadedForQuestions = async (): Promise<void> => {
      const missing = st.flatTocList.filter(
        (e) => st.maamarCache[e.maamar_id] === undefined,
      );
      if (missing.length === 0) return;
      const CONCURRENCY = 12;
      let idx = 0;
      const worker = async (): Promise<void> => {
        while (idx < missing.length) {
          const entry = missing[idx++];
          if (entry === undefined) break;
          st.maamarCache[entry.maamar_id] = await loadData<Maamar>(
            entry.shard_path,
          );
        }
      };
      await Promise.all(
        Array.from({ length: Math.min(CONCURRENCY, missing.length) }, () =>
          worker(),
        ),
      );
      patchAppBridgeSnapshot({ maamarCache: { ...st.maamarCache } });
    };

    const syncDrawerBridgeState = (): void => {
      patchAppBridgeSnapshot({
        activeDrawerCit: st.activeDrawerCit,
        activeDrawerAnchorIdx: st.activeDrawerAnchorIdx,
        activeDrawerFootnoteNum: st.activeDrawerFootnoteNum,
        activeDrawerAuditId: st.activeDrawerAuditId,
        activeDrawerParallelId: st.activeDrawerParallelId,
        activeDrawerParallel: st.activeDrawerParallel,
        activeDrawerSelfRefId: st.activeDrawerSelfRefId,
        activeDrawerSelfRef: st.activeDrawerSelfRef,
      });
    };

    const closeDrawerState = (): void => {
      st.activeDrawerCit = null;
      st.activeDrawerAnchorIdx = null;
      st.activeDrawerFootnoteNum = null;
      st.activeDrawerAuditId = null;
      st.activeDrawerParallelId = null;
      st.activeDrawerParallel = null;
      st.activeDrawerSelfRefId = null;
      st.activeDrawerSelfRef = null;
      syncDrawerBridgeState();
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
      patchAppBridgeSnapshot({ maamarCache: { ...st.maamarCache } });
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

      bumpMistakeRevision();
      patchAppBridgeSnapshot({
        mistakeModalTab: st.mistakeModalTab,
        mistakeConfirmClear: st.mistakeConfirmClear,
        mistakeDraft: st.mistakeDraft,
      });
      openModalShell("mistakes");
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
        });
        syncStaticLinkHrefs();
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
        const prevAxis = st.tocAxis;
        const prevQuery = st.tocQuery;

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
          (route.axis !== prevAxis || route.q !== prevQuery);

        if (!keepMobileTocOpen) closeMobileToc();

        st.activeView = targetView;
        patchAppBridgeSnapshot({ activeView: targetView });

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
            }
          }
          const segChanged = route.seg !== prevSeg || route.sub !== prevSub;

          st.currentMaamarId = maamarId;
          st.currentSegIndex = route.seg;
          st.currentSubSegIndex = route.sub;
          st.tocAxis = route.axis;
          st.tocQuery = route.q;
          st.studyMode = route.mode;
          st.highlightedKushyaId = route.kushya;
          st.kinyanRevealed = nextRevealed;

          if (
            maamarId !== null &&
            tocEntry !== undefined &&
            st.maamarCache[maamarId] === undefined
          ) {
            if (mounted) setLoadingMaamarHeaderHe(tocEntry.header_he);
            const loaded = await loadData<Maamar>(tocEntry.shard_path);
            if (!mounted || navCtx.signal?.aborted === true) return;
            st.maamarCache[maamarId] = loaded;
            setLoadingMaamarHeaderHe(null);
          }

          if (maamarId !== null && st.maamarCache[maamarId] !== undefined) {
            st.currentMaamar = st.maamarCache[maamarId];
            void ensureAuditsForSection(
              st.currentMaamar.section_id || tocEntry?.section_id,
            );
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

          suppressScrollSpyUntil = performance.now() + 350;
          patchAppBridgeSnapshot({
            maamarCache: { ...st.maamarCache },
            tocAxis: st.tocAxis,
            tocQuery: st.tocQuery,
            studyMode: st.studyMode,
            iyunStreamFilter: st.iyunStreamFilter,
            iyunCourtFilter: st.iyunCourtFilter,
            returnTrail: [...st.returnTrail],
            currentMaamarId: st.currentMaamarId,
            currentMaamar: st.currentMaamar,
            currentSegIndex: st.currentSegIndex,
            currentSubSegIndex: st.currentSubSegIndex,
            highlightedKushyaId: st.highlightedKushyaId,
            kinyanRevealed: new Set(st.kinyanRevealed),
            continueReading: st.continueReading,
          });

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
              kushyaToggledOff);

          requestAnimationFrame(() => {
            if (info?.isInitial === true) {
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
                  behavior:
                    navCtx.navigationType === "traverse" ? "auto" : "smooth",
                });
              }
            }
          });

          if (route.footnote !== null) {
            await Promise.all([
              ensureAuditsForSection(st.currentMaamar?.section_id),
              st.unresolvedReady,
              st.collectiveMotifsReady,
            ]);
            if (!mounted || navCtx.signal?.aborted === true) return;
            const numberedCits = getNumberedCitations(st.currentMaamar);
            const foundCit = resolveCitationParam(numberedCits, route.footnote);
            if (foundCit !== null) {
              st.activeDrawerCit = foundCit;
              st.activeDrawerAnchorIdx = route.anchor ?? 0;
              st.activeDrawerFootnoteNum = foundCit._num;
              st.activeDrawerAuditId = null;
              st.activeDrawerParallelId = null;
              st.activeDrawerParallel = null;
              st.activeDrawerSelfRefId = null;
              st.activeDrawerSelfRef = null;
              syncDrawerBridgeState();
            } else {
              closeDrawerState();
            }
          } else if (route.audit !== null) {
            await ensureAuditLoaded(route.audit, st.currentMaamar?.section_id);
            if (!mounted || navCtx.signal?.aborted === true) return;
            st.activeDrawerCit = null;
            st.activeDrawerAnchorIdx = null;
            st.activeDrawerFootnoteNum = null;
            st.activeDrawerAuditId = route.audit;
            st.activeDrawerParallelId = null;
            st.activeDrawerParallel = null;
            st.activeDrawerSelfRefId = null;
            st.activeDrawerSelfRef = null;
            syncDrawerBridgeState();
          } else if (route.parallel !== null) {
            await ensureAuditsForSection(st.currentMaamar?.section_id);
            if (!mounted || navCtx.signal?.aborted === true) return;
            const parObj = (st.currentMaamar?.parallels ?? []).find(
              (p) => p.parallel_id === route.parallel,
            );
            if (parObj !== undefined) {
              st.activeDrawerCit = null;
              st.activeDrawerAnchorIdx = null;
              st.activeDrawerFootnoteNum = null;
              st.activeDrawerAuditId = null;
              st.activeDrawerParallelId = parObj.parallel_id;
              st.activeDrawerParallel = parObj;
              st.activeDrawerSelfRefId = null;
              st.activeDrawerSelfRef = null;
              syncDrawerBridgeState();
            } else {
              closeDrawerState();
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
              syncDrawerBridgeState();
            } else {
              closeDrawerState();
            }
          } else {
            closeDrawerState();
          }
        } else if (targetView === "topics") {
          closeDrawerState();
          st.topicSubtab = route.subtab;
          st.topicQuery = route.q;
          st.lastTopicsRoute = { ...route, view: "topics", modal: null };
          patchAppBridgeSnapshot({
            topicSubtab: st.topicSubtab,
            topicQuery: st.topicQuery,
          });
          if (prevView !== "topics" && info?.isInitial !== true) {
            window.scrollTo({ top: 0, behavior: "auto" });
          }
        } else if (targetView === "sources") {
          closeDrawerState();
          const validCorpus =
            route.corpus === "all" ||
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
          patchAppBridgeSnapshot({
            sourceCorpusFilter: st.sourceCorpusFilter,
            sourceQuery: st.sourceQuery,
          });
          if (prevView !== "sources" && info?.isInitial !== true) {
            window.scrollTo({ top: 0, behavior: "auto" });
          }
        } else {
          closeDrawerState();
          st.focusedThemeId = route.themeId;
          st.lastThemesRoute = { ...route, view: "themes", modal: null };
          patchAppBridgeSnapshot({ focusedThemeId: st.focusedThemeId });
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
            openModalShell("provenance");
          }
        } else {
          closeProvenanceModalState();
        }

        syncStaticLinkHrefs();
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
        const next = new Set(st.collapsedTocGroups);
        if (next.has(key)) next.delete(key);
        else next.add(key);
        st.collapsedTocGroups = next;
        patchAppBridgeSnapshot({ collapsedTocGroups: next });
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
      ensureGraphAndAllMaamarimForTopics: async () => {
        await Promise.all([
          ensureAllMaamarimLoadedForQuestions(),
          st.graphReady,
        ]);
      },
      ensureGraphForTopics: async () => {
        await st.graphReady;
      },
      ensureCollectiveMotifsForTopics: async () => {
        await st.collectiveMotifsReady;
      },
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
      getAllDataModuleLoaders: () => Object.values(DATA_MODULES),
      cacheMaamar: (id, mDoc) => {
        st.maamarCache[id] = mDoc;
        patchAppBridgeSnapshot({ maamarCache: { ...st.maamarCache } });
      },
      applyPrintOptions: (opts: PrintOptions) => {
        const b = document.body;
        b.classList.toggle("print-no-mavo", !opts.includeMavo);
        b.classList.toggle("print-no-glosses", !opts.includeGlosses);
        b.classList.toggle("print-no-hearot", !opts.includeHearot);
        b.classList.toggle("print-no-iyunim", !opts.includeIyunim);
        b.classList.toggle("print-no-notes", !opts.includeNotes);
        b.classList.toggle("print-two-col", opts.twoColumn);
        closeProvenanceModalState();
        setTimeout(() => { window.print(); }, 60);
      },
      toggleLearned: (maamarId) => {
        toggleMaamarLearned(maamarId);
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

    const onMouseUp = (): void => {
      setTimeout(() => {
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
      if (
        target?.closest("#display-prefs-popover, #btn-display-prefs") === null
      ) {
        closeDisplayPrefs();
      }
      if (
        target?.closest(
          ".rt-abbr, .term-gloss, .text-typo, .seg-gloss-chip, #rt-popover",
        ) === null
      ) {
        hideRtPopover();
      }
      if (
        st.isMobileControlsOpen &&
        target?.closest("#toolbar-actions") === null &&
        target.closest("#btn-mobile-controls") === null
      ) {
        closeMobileControls();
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
        const idx = st.flatTocList.findIndex(
          (x) => x.maamar_id === st.currentMaamarId,
        );
        if (idx >= 0) {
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
          closeDrawerByNav();
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);

    const onScroll = (): void => {
      const popScrollY = getActivePopoverScrollY();
      if (popScrollY === null || Math.abs(window.scrollY - popScrollY) > 4) {
        hideRtPopover();
      }
      hidePreviewPopover();

      // Reading progress fill update without triggering React re-renders on scroll
      const fill = document.getElementById("reading-progress-fill");
      const sheet = document.getElementById("sefer-sheet");
      if (fill !== null && sheet !== null && st.activeView === "reader") {
        const rect = sheet.getBoundingClientRect();
        const total = Math.max(1, sheet.offsetHeight - window.innerHeight * 0.55);
        const scrolled = Math.max(0, -rect.top + 80);
        const pct = Math.min(100, Math.max(0, Math.round((scrolled / total) * 100)));
        fill.style.width = `${String(pct)}%`;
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
          void router.navigate(getCurrentStateRoute({ seg, sub }), {
            replace: true,
            info: { source: "scroll-sync", preserveFocus: true },
          });
        }
      }, 180);
    };
    window.addEventListener("scroll", onScroll, { passive: true });

    const onResize = (): void => {
      hideRtPopover();
      syncTopBarHeight();
      setViewportWidth(window.innerWidth);
      if (window.innerWidth > MOBILE_BREAKPOINT) {
        closeMobileToc();
        closeMobileControls();
      }
    };
    window.addEventListener("resize", onResize, { passive: true });

    if ("serviceWorker" in navigator && import.meta.env.PROD) {
      void navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }

    const isMounted = (): boolean => mounted;

    // Bootstrap corpus data & router
    void (async () => {
      try {
        const [manifest, toc, topics, sources, themes] = await Promise.all([
          loadData<Manifest>("data/manifest.json"),
          loadData<TocDocument>("data/toc.json"),
          loadData<TopicsDocument>("data/indexes/topics.json"),
          loadData<SourcesDocument>("data/indexes/sources.json"),
          loadData<ThemesDocument>("data/themes.json"),
        ]);
        if (!isMounted()) return;
        st.manifest = manifest;
        st.toc = toc;
        st.topics = topics;
        st.sources = sources;
        st.themes = themes;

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
                st.flatTocList.push(enriched);
                st.tocById[m.maamar_id] = enriched;
              }
            }
          }
        }

        patchAppBridgeSnapshot({
          manifest,
          toc,
          topics,
          sources,
          themes,
          flatTocList: st.flatTocList,
          tocById: st.tocById,
        });

        const graphPath = manifest.entrypoints.beit_midrash_graph;
        st.graphReady =
          graphPath !== undefined && graphPath !== ""
            ? loadData<GraphDocument>(graphPath)
                .then((gDoc) => {
                  st.graph = gDoc;
                  patchAppBridgeSnapshot({ graph: gDoc });
                })
                .catch(() => {
                  st.graph = null;
                })
            : Promise.resolve();

        const collectiveMotifsPath = manifest.entrypoints.collective_motifs;
        st.collectiveMotifsReady =
          collectiveMotifsPath !== undefined && collectiveMotifsPath !== ""
            ? loadData<CollectiveMotifsDocument>(collectiveMotifsPath)
                .then((cmDoc) => {
                  st.collectiveMotifs = cmDoc;
                  const byId: Record<string, CollectiveMotif> = {};
                  for (const m of cmDoc.motifs) {
                    if (m.motif_id !== "") byId[m.motif_id] = m;
                  }
                  st.collectiveMotifsById = byId;
                  patchAppBridgeSnapshot({
                    collectiveMotifs: cmDoc,
                    collectiveMotifsById: byId,
                  });
                })
                .catch(() => {
                  st.collectiveMotifs = null;
                  st.collectiveMotifsById = {};
                })
            : Promise.resolve();

        st.auditsReady = loadData<AuditShardIndexDoc>(manifest.entrypoints.audits)
          .then(async (audDoc) => {
            if (audDoc.audits !== undefined) {
              for (const a of audDoc.audits) {
                st.auditsById[a.audit_id] = a;
              }
              patchAppBridgeSnapshot({ auditsById: { ...st.auditsById } });
              return;
            }
            if (audDoc.files !== undefined) {
              st.auditShardIndex = audDoc;
              const globalPath =
                manifest.entrypoints.audits_global ?? "data/audits/global.json";
              try {
                const gDoc = await loadData<AuditShardIndexDoc>(globalPath);
                for (const a of gDoc.audits ?? []) {
                  st.auditsById[a.audit_id] = a;
                }
              } catch {
                // ignore missing global shard
              }
              st.auditShardsLoaded.add("global");
              patchAppBridgeSnapshot({ auditsById: { ...st.auditsById } });
            }
          })
          .catch(() => undefined);

        const unresPath = manifest.entrypoints.unresolved_sources;
        st.unresolvedReady = loadData<UnresolvedDoc>(unresPath)
          .then((unresDoc) => {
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
            patchAppBridgeSnapshot({
              unresolvedById: { ...st.unresolvedById },
              unresolvedByCitId: { ...st.unresolvedByCitId },
              unresolvedBySourceKey: { ...st.unresolvedBySourceKey },
            });
          })
          .catch(() => undefined);

        // Canonicalize legacy hash URLs
        const initialParsed = router.getCurrentRoute();
        const legacyHash = window.location.hash.replace(/^#/, "");
        if (
          initialParsed.view === "reader" &&
          initialParsed.maamarId === null &&
          !initialParsed.isUnknownPath &&
          legacyHash !== "" &&
          st.tocById[legacyHash] !== undefined
        ) {
          const canonical = router.buildUrl({
            view: "reader",
            maamarId: legacyHash,
          });
          window.history.replaceState(null, "", canonical);
        }

        router.start((route, ctx) => void applyRoute(route, ctx));
        await applyRoute(router.getCurrentRoute(), {
          navigationType: "initial",
          info: { isInitial: true },
        });
      } catch (err) {
        if (isMounted()) {
          setCorpusError(err instanceof Error ? err.message : String(err));
        }
      }
    })();

    return () => {
      mounted = false;
      clearPendingSelection();
      if (toastTimer !== undefined) clearTimeout(toastTimer);
      if (searchNavTimer !== undefined) clearTimeout(searchNavTimer);
      if (scrollSpyTimer !== undefined) clearTimeout(scrollSpyTimer);
      router.stop();
      ro?.disconnect();
      mq.removeEventListener("change", onMqChange);
      drawerSwipe?.destroy();
      modalSwipe?.destroy();
      document.removeEventListener("pointerdown", onPointerDownCapture, true);
      document.removeEventListener("mouseup", onMouseUp);
      document.removeEventListener("click", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onResize);
    };
  }, []);

  // Derive shell overlay/dock/a11y flags cleanly
  const isMobileViewport = viewportWidth <= MOBILE_BREAKPOINT;
  const isDesktopDockViewport = viewportWidth >= DESKTOP_DOCK_BREAKPOINT;

  const drawerOpen =
    cit !== null || par !== null || auditId !== null || sr !== null;
  const isCitationDrawer = cit !== null;
  const isDrawerUnavailable =
    cit !== null && isSourceTextUnavailable(cit);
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
    drawerTitle = isDrawerUnavailable
      ? dict.drawerUnavailTitle(refUi)
      : dict.drawerCitTitle(refUi);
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
      <header className="top-bar no-print" ref={topBarRef}>
        <TopBar />
      </header>

      <div
        id="toc-backdrop"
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
          <SeferReader
            loadingMaamarHeaderHe={loadingMaamarHeaderHe}
            corpusError={corpusError}
            readingProgressPct={0}
          />
        </div>

        <div
          id="view-topics"
          className={`view-panel${activeView === "topics" ? " active" : ""}`}
        >
          <div className="index-page-container">
            <TopicsView />
          </div>
        </div>

        <div
          id="view-sources"
          className={`view-panel${activeView === "sources" ? " active" : ""}`}
        >
          <div className="index-page-container">
            <SourcesView />
          </div>
        </div>

        <div
          id="view-themes"
          className={`view-panel${activeView === "themes" ? " active" : ""}`}
        >
          <div className="index-page-container">
            <ThemesView />
          </div>
        </div>
      </div>

      <div
        id="drawer-backdrop"
        ref={drawerBackdropRef}
        className={`drawer-backdrop no-print${drawerBackdropHidden ? " hidden" : ""}`}
        onClick={() => actions.closeDrawerByNav?.()}
      />

      <aside
        id="source-drawer"
        ref={drawerRef}
        className={`source-drawer no-print${drawerOpen ? "" : " hidden"}${isDrawerUnavailable ? " is-unavailable" : ""}`}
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
              className={`icon-btn${isCitationDrawer ? "" : " hidden"}`}
              title={dict.prevCitTitle}
              aria-label={dict.prevCitTitle}
              dir={dir}
              onClick={() => actions.stepCitationInDrawer?.(-1)}
            >
              ‹
            </button>
            <button
              type="button"
              id="btn-drawer-next-cit"
              className={`icon-btn${isCitationDrawer ? "" : " hidden"}`}
              title={dict.nextCitTitle}
              aria-label={dict.nextCitTitle}
              dir={dir}
              onClick={() => actions.stepCitationInDrawer?.(1)}
            >
              ›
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
              📌
            </button>
            <button
              type="button"
              id="btn-close-drawer"
              className="icon-btn"
              aria-label={dict.closeAria}
              dir={dir}
              onClick={() => actions.closeDrawerByNav?.()}
            >
              ✕
            </button>
          </div>
        </div>
        <div
          id="drawer-body"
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
              ✕
            </button>
          </div>
          <div
            id="modal-body"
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

      <div
        id="display-prefs-popover"
        className={`display-prefs-popover no-print${isDisplayPrefsOpen ? "" : " hidden"}`}
        role="dialog"
        aria-label={dict.displayPrefsTitle}
        onClick={(e) => { e.stopPropagation(); }}
      >
        <DisplayPrefsPopover />
      </div>

      <ToastBanner />
    </>
  );
}
