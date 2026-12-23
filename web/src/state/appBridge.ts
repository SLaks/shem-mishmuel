/**
 * Reactive `useSyncExternalStore` bridge allowing React strangler-fig islands
 * to subscribe to application state and invoke coordinator actions during
 * incremental migration off `web/app.js`.
 */

import { useSyncExternalStore } from "react";
import type { MistakeCategoryId, MistakeLocation } from "../../mistake-store.ts";
import type { LastRead } from "../../study-store.ts";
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
  PrintPreset,
  ReadingLensLevel,
  ReturnTrailEntry,
  SelfRef,
  SharedStandoffPack,
  SourceAppearance,
  StudyHubTab,
  StudyMode,
  Theme,
  ThemeItem,
  ThemesDocument,
  TocAxis,
  TocDocument,
  TocEntry,
  TopicSubtab,
  TopicsDocument,
  SourcesDocument,
  UiLang,
  UnresolvedEntry,
  WordLookupTarget,
} from "../types/corpus.ts";

export interface MistakeDraft {
  readonly editingId: string | null;
  readonly category: MistakeCategoryId;
  readonly selectedText: string;
  readonly context: string;
  readonly location: Partial<MistakeLocation>;
}

export interface ToastState {
  readonly message: string;
  readonly visible: boolean;
  readonly dir: "ltr" | "rtl";
}

export interface PrintOptions {
  readonly includeMavo: boolean;
  readonly includeGlosses: boolean;
  readonly includeHearot: boolean;
  readonly includeIyunim: boolean;
  readonly includeNotes: boolean;
  readonly twoColumn: boolean;
  readonly dualBand?: boolean;
  readonly includeQr?: boolean;
  readonly preset?: PrintPreset;
}

export interface AppBridgeSnapshot {
  readonly uiLang: UiLang;
  readonly theme: Theme;
  readonly activeView: ActiveView;
  readonly visitedViews: Readonly<Record<ActiveView, boolean>>;
  readonly tocAxis: TocAxis;
  readonly tocQuery: string;
  readonly studyMode: StudyMode;
  readonly readingLens: ReadingLensLevel;
  readonly showNikud: boolean;
  readonly showPunct: boolean;
  readonly fontScale: number;
  readonly fontFamily: FontFamily;
  readonly density: Density;
  readonly inlineRt: boolean;
  readonly inlineTypos: boolean;
  readonly quietMarkup: boolean;
  readonly showInlineSubheadings: boolean;
  readonly showPivotBold: boolean;
  readonly focusMode: boolean;
  readonly isDrawerDocked: boolean;
  readonly wordLookupMode: boolean;
  readonly wordLookupTarget: WordLookupTarget | null;
  readonly isCompassOpen: boolean;
  readonly compassTransitionSeq: number;
  readonly compassTransitionDir: CompassDirection;
  readonly compassHistory: readonly CompassHistoryEntry[];
  readonly isBlueprintOpen: boolean;
  readonly graphTrail: GraphTrailState | null;
  readonly pinnedPanes: readonly PinnedStudyPane[];
  readonly inlinePopinSegs: Readonly<Record<number, readonly PinnedStudyPane[]>>;
  readonly sharedLayer: SharedStandoffPack | null;
  readonly printIncludeQr: boolean;

  readonly manifest: Manifest | null;
  readonly toc: TocDocument | null;
  readonly topics: TopicsDocument | null;
  readonly sources: SourcesDocument | null;
  readonly themes: ThemesDocument | null;
  readonly graph: GraphDocument | null;
  readonly collectiveMotifs: CollectiveMotifsDocument | null;
  readonly flatTocList: readonly TocEntry[];
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly tocIndexById: Readonly<Record<string, number>>;
  readonly themesById: Readonly<Record<string, ThemeItem>>;
  readonly triadsByMaamarId: Readonly<Record<string, LineageTriadItem>>;
  readonly sourcesByRef: Readonly<Record<string, readonly SourceAppearance[]>>;
  readonly maamarCache: Readonly<Record<string, Maamar>>;
  readonly auditsById: Readonly<Record<string, AuditEntry>>;
  readonly unresolvedById: Readonly<Record<string, UnresolvedEntry>>;
  readonly unresolvedByCitId: Readonly<Record<string, UnresolvedEntry>>;
  readonly unresolvedBySourceKey: Readonly<Record<string, readonly UnresolvedEntry[]>>;
  readonly collectiveMotifsById: Readonly<Record<string, CollectiveMotif>>;

  readonly loadingMaamarHeaderHe: string | null;
  readonly corpusError: string | null;

  readonly currentMaamarId: string | null;
  readonly currentMaamar: Maamar | null;
  readonly currentSegIndex: number | null;
  readonly currentSubSegIndex: number | null;
  readonly highlightedKushyaId: string | null;
  readonly kinyanRevealed: ReadonlySet<string>;
  readonly openNoteSegs: ReadonlySet<string>;
  readonly returnTrail: readonly ReturnTrailEntry[];
  readonly continueReading: LastRead | null;

  readonly activeDrawerCit: Citation | null;
  readonly activeDrawerAnchorIdx: number | null;
  readonly activeDrawerFootnoteNum: number | null;
  readonly activeDrawerAuditId: string | null;
  readonly activeDrawerParallelId: string | null;
  readonly activeDrawerParallel: Parallel | null;
  readonly activeDrawerSelfRefId: string | null;
  readonly activeDrawerSelfRef: SelfRef | null;
  readonly iyunStreamFilter: string;
  readonly iyunCourtFilter: string;

  readonly activeModalType: ModalType;
  readonly studyHubTab: StudyHubTab;
  readonly mistakeModalTab: MistakeModalTab;
  readonly mistakeFilterCategory: string;
  readonly mistakeDraft: MistakeDraft | null;
  readonly mistakeConfirmClear: boolean;
  readonly isDisplayPrefsOpen: boolean;
  readonly isMobileControlsOpen: boolean;
  readonly isMobileTocOpen: boolean;
  readonly mainTabHrefs: {
    readonly reader: string;
    readonly topics: string;
    readonly sources: string;
    readonly themes: string;
  };
  readonly provenanceHref: string;
  readonly expandedTocGroups: ReadonlySet<string>;

  readonly topicSubtab: TopicSubtab;
  readonly topicNodeId: string | null;
  readonly topicNodeFromMaamarId: string | null;
  readonly topicQuery: string;
  readonly sourceCorpusFilter: string;
  readonly sourceQuery: string;
  readonly focusedThemeId: string | null;

  readonly toast: ToastState;
  readonly studyRevision: number;
  readonly mistakeRevision: number;
  readonly actionsReady: boolean;
}

export interface AppBridgeActions {
  readonly closeActiveModal: () => void;
  readonly setStudyHubTab: (tab: StudyHubTab) => void;
  readonly setMistakeModalTab: (tab: MistakeModalTab) => void;
  readonly setMistakeFilterCategory: (category: string) => void;
  readonly setMistakeDraft: (draft: MistakeDraft | null) => void;
  readonly setMistakeConfirmClear: (confirm: boolean) => void;
  readonly navigate: (url: string, options?: { readonly replace?: boolean; readonly info?: unknown }) => void;
  readonly buildMaamarUrl: (
    maamarId: string,
    opts?: {
      readonly seg?: number | null;
      readonly sub?: number | null;
      readonly citation?: number | string | null;
      readonly kushya?: string | null;
      readonly parallel?: string | null;
      readonly selfRef?: string | null;
      readonly selfref?: string | null;
      readonly audit?: string | null;
      readonly footnote?: string | null;
      readonly anchor?: number | null;
      readonly revealed?: string | readonly string[] | null;
      readonly lens?: ReadingLensLevel | null;
      readonly preserveReaderPrefs?: boolean;
    },
  ) => string;
  readonly buildStudyModeUrl: (mode: StudyMode) => string;
  readonly buildReadingLensUrl: (lens: ReadingLensLevel) => string;
  readonly buildReaderRouteUrl: (overrides: Record<string, unknown>) => string;
  readonly buildTocAxisUrl: (axis: TocAxis) => string;
  readonly buildTopicsUrl: (subtab: TopicSubtab, q: string) => string;
  readonly buildTopicNodeUrl: (nodeId: string, fromMaamarId?: string | null) => string;
  readonly buildSourcesUrl: (corpus: string, q: string) => string;
  readonly buildThemesUrl: (themeId?: string | null) => string;
  readonly buildAuditUrl: (auditId: string) => string;
  readonly findChainTargetHref: (node: { readonly citation_id?: string }) => string | null;
  readonly openMistakeModal: (opts?: {
    readonly tab?: MistakeModalTab;
    readonly category?: MistakeCategoryId;
    readonly selectedText?: string;
    readonly context?: string;
    readonly location?: Partial<MistakeLocation>;
    readonly editingId?: string | null;
  }) => void;
  readonly buildCurrentMistakeLocation: (overrides?: Partial<MistakeLocation>) => Partial<MistakeLocation>;
  readonly formatMistakeLocationSummary: (loc?: Partial<MistakeLocation>) => string;
  readonly syncMistakeCountBadge: () => void;
  readonly rerenderActiveViews: () => void;
  readonly showToast: (msg: string) => void;
  readonly applyTheme: (theme: Theme, persist?: boolean) => void;
  readonly applyDisplayPrefs: () => void;
  readonly setFontFamily: (family: FontFamily) => void;
  readonly setDensity: (density: Density) => void;
  readonly setInlinePref: (
    pref:
      | "inlineRt"
      | "inlineTypos"
      | "quietMarkup"
      | "showInlineSubheadings"
      | "showPivotBold",
    enabled: boolean,
  ) => void;
  readonly closeDisplayPrefs: () => void;
  readonly setUiLanguage: (lang: UiLang) => void;
  readonly toggleNikud: () => void;
  readonly togglePunct: () => void;
  readonly stepFontScale: (delta: number) => void;
  readonly cycleTheme: () => void;
  readonly toggleDisplayPrefs: () => void;
  readonly toggleMobileControls: () => void;
  readonly closeMobileControls: (opts?: { readonly restoreFocus?: boolean }) => void;
  readonly toggleMobileToc: () => void;
  readonly closeMobileToc: (opts?: { readonly restoreFocus?: boolean }) => void;
  readonly openSearchModal: () => void;
  readonly openStudyHubModal: () => void;
  readonly openMistakeReportFromTopbar: () => void;
  readonly openMistakeReportFromDrawer: () => void;
  readonly setTocAxis: (axis: TocAxis) => void;
  readonly setTocQuery: (query: string, immediate?: boolean) => void;
  readonly toggleTocGroupCollapse: (key: string) => void;
  readonly setTopicQuery: (query: string, immediate?: boolean) => void;
  readonly setSourceQuery: (query: string, immediate?: boolean) => void;
  readonly ensureGraphAndAllMaamarimForTopics: () => Promise<void>;
  readonly ensureGraphForTopics: () => Promise<void>;
  readonly ensureCollectiveMotifsForTopics: () => Promise<void>;
  readonly toggleFocusMode: () => void;
  readonly openPrintModal: () => void;
  readonly openShortcutsModal: () => void;
  readonly toggleLearned: (maamarId: string) => void;
  readonly toggleBookmarkSeg: (segIndex: number) => void;
  readonly toggleNoteSeg: (segIndex: number) => void;
  readonly saveNoteSeg: (segIndex: number, text: string) => void;
  readonly deleteNoteSeg: (segIndex: number) => void;
  readonly cancelNoteSeg: (segIndex: number) => void;
  readonly copySegmentWithAttribution: (rawText: string, segIndex: number) => void;
  readonly addHighlightSeg: (segIndex: number, text: string) => void;
  readonly removeHighlightSeg: (segIndex: number, text: string) => void;
  readonly reportMistakeFromSegment: (segIndex: number) => void;
  readonly reportMistakeFromParallel: (parallelId: string) => void;
  readonly reportMistakeFromSelection: (segIndex: number, text: string) => void;
  readonly reportMistakeFromPopover: () => void;
  readonly setIyunStreamFilter: (stream: string) => void;
  readonly setIyunCourtFilter: (court: string) => void;
  readonly revealKinyanKey: (key: string) => void;
  readonly setKinyanAllRevealed: (revealAll: boolean) => void;
  readonly navigateReturnTrail: () => void;
  readonly clearReturnTrail: () => void;
  readonly stepCitationInDrawer: (delta: number) => void;
  readonly toggleDrawerDock: () => void;
  readonly closeDrawerByNav: () => void;
  readonly loadDataModule: (relPath: string) => Promise<unknown>;
  readonly getAllDataModuleLoaders: () => readonly (() => Promise<unknown>)[];
  readonly prefetchMaamar: (maamarId: string) => void;
  readonly cacheMaamar: (maamarId: string, maamar: Maamar) => void;
  readonly cacheMaamarBatch: (entries: readonly (readonly [string, Maamar])[]) => void;
  readonly applyPrintOptions: (opts: PrintOptions) => void;
  readonly toggleWordLookupMode: () => void;
  readonly openWordLookup: (target: WordLookupTarget | null) => void;
  readonly toggleCompass: () => void;
  readonly navigateViaCompass: (
    maamarId: string,
    opts: { readonly direction: CompassDirection; readonly seg?: number | null },
  ) => void;
  readonly stepCompassBack: () => void;
  readonly toggleBlueprint: () => void;
  readonly startGraphTrail: (trail: GraphTrailState) => void;
  readonly stepGraphTrail: (delta: number) => void;
  readonly exitGraphTrail: () => void;
  readonly pinStudyPane: (pane: PinnedStudyPane, mode?: "desk" | "popin") => void;
  readonly toggleCollapseStudyPane: (id: string) => void;
  readonly unpinStudyPane: (id: string, segIndex?: number) => void;
  readonly shareChavrusaLayer: () => Promise<void>;
  readonly importSharedLayer: () => void;
  readonly dismissSharedLayer: () => void;
}

const DEFAULT_SNAPSHOT: AppBridgeSnapshot = {
  uiLang: "he",
  theme: "light",
  activeView: "reader",
  visitedViews: { reader: false, topics: false, sources: false, themes: false },
  tocAxis: "parsha",
  tocQuery: "",
  studyMode: "elucidated",
  readingLens: 3,
  showNikud: true,
  showPunct: true,
  fontScale: 1.0,
  fontFamily: "frank",
  density: "standard",
  inlineRt: false,
  inlineTypos: false,
  quietMarkup: false,
  showInlineSubheadings: true,
  showPivotBold: false,
  focusMode: false,
  isDrawerDocked: false,
  wordLookupMode: false,
  wordLookupTarget: null,
  isCompassOpen: false,
  compassTransitionSeq: 0,
  compassTransitionDir: "neutral",
  compassHistory: [],
  isBlueprintOpen: false,
  graphTrail: null,
  pinnedPanes: [],
  inlinePopinSegs: {},
  sharedLayer: null,
  printIncludeQr: true,

  manifest: null,
  toc: null,
  topics: null,
  sources: null,
  themes: null,
  graph: null,
  collectiveMotifs: null,
  flatTocList: [],
  tocById: {},
  tocIndexById: {},
  themesById: {},
  triadsByMaamarId: {},
  sourcesByRef: {},
  maamarCache: {},
  auditsById: {},
  unresolvedById: {},
  unresolvedByCitId: {},
  unresolvedBySourceKey: {},
  collectiveMotifsById: {},

  loadingMaamarHeaderHe: null,
  corpusError: null,

  currentMaamarId: null,
  currentMaamar: null,
  currentSegIndex: null,
  currentSubSegIndex: null,
  highlightedKushyaId: null,
  kinyanRevealed: new Set(),
  openNoteSegs: new Set(),
  returnTrail: [],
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

  activeModalType: null,
  studyHubTab: "bookmarks",
  mistakeModalTab: "report",
  mistakeFilterCategory: "all",
  mistakeDraft: null,
  mistakeConfirmClear: false,
  isDisplayPrefsOpen: false,
  isMobileControlsOpen: false,
  isMobileTocOpen: false,
  mainTabHrefs: {
    reader: "/",
    topics: "/topics",
    sources: "/sources",
    themes: "/themes",
  },
  provenanceHref: "/?modal=provenance",
  expandedTocGroups: new Set(),

  topicSubtab: "concepts",
  topicNodeId: null,
  topicNodeFromMaamarId: null,
  topicQuery: "",
  sourceCorpusFilter: "all",
  sourceQuery: "",
  focusedThemeId: null,

  toast: { message: "", visible: false, dir: "rtl" },
  studyRevision: 0,
  mistakeRevision: 0,
  actionsReady: false,
};

let snapshot: AppBridgeSnapshot = DEFAULT_SNAPSHOT;
const actions: Partial<AppBridgeActions> = {};
const listeners = new Set<() => void>();

function emitChange(): void {
  for (const listener of listeners) {
    listener();
  }
}

export function subscribeAppBridge(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getAppBridgeSnapshot(): AppBridgeSnapshot {
  return snapshot;
}

export function patchAppBridgeSnapshot(patch: Partial<AppBridgeSnapshot>): void {
  const cur = snapshot as unknown as Record<string, unknown>;
  const nxt = patch as unknown as Record<string, unknown>;
  let changed = false;
  for (const key of Object.keys(nxt)) {
    if (!Object.is(cur[key], nxt[key])) {
      changed = true;
      break;
    }
  }
  if (!changed) return;
  snapshot = { ...snapshot, ...patch };
  emitChange();
}

export function bumpStudyRevision(): void {
  snapshot = { ...snapshot, studyRevision: snapshot.studyRevision + 1 };
  emitChange();
}

export function bumpMistakeRevision(): void {
  snapshot = { ...snapshot, mistakeRevision: snapshot.mistakeRevision + 1 };
  emitChange();
}

export function registerAppBridgeActions(nextActions: Partial<AppBridgeActions>): void {
  Object.assign(actions, nextActions);
  patchAppBridgeSnapshot({ actionsReady: true });
}

export function getAppBridgeActions(): Partial<AppBridgeActions> {
  return actions;
}

export function useAppSelector<T>(selector: (state: AppBridgeSnapshot) => T): T {
  return useSyncExternalStore(
    subscribeAppBridge,
    () => selector(snapshot),
    () => selector(snapshot),
  );
}
