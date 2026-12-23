/**
 * Client-side Path Router for Shem MiShmuel
 * Powered by the modern Navigation API (`window.navigation`) and `URLPattern`,
 * with a transparent History API (`pushState`/`popstate`) + RegExp fallback.
 */

export type RouteView = "reader" | "topics" | "sources" | "themes";
export type StudyMode = "elucidated" | "pure" | "kinyan";
export type ReadingLensLevel = 0 | 1 | 2 | 3 | 4;
export type TocAxis = "parsha" | "year" | "occasions" | "headers";
export type TopicSubtab =
  | "concepts"
  | "primers"
  | "questions"
  | "bridges"
  | "meshalim"
  | "lineage"
  | "dynasty"
  | "expounders"
  | "motifs"
  | "graph"
  | "river"
  | "node";

export interface ParsedRoute {
  view: RouteView;
  maamarId: string | null;
  seg: number | null;
  sub: number | null;
  footnote: string | null;
  anchor: number | null;
  audit: string | null;
  parallel: string | null;
  selfref: string | null;
  kushya: string | null;
  mode: StudyMode;
  lens: ReadingLensLevel;
  /** Normalized tokens: optional `"mavo"` first, then ascending segment numbers as strings. */
  revealed: string[];
  axis: TocAxis;
  q: string;
  subtab: TopicSubtab;
  nodeId: string | null;
  fromMaamarId: string | null;
  corpus: string;
  themeId: string | null;
  modal: "provenance" | null;
  isUnknownPath: boolean;
}

export type RevealedInput = string | readonly unknown[] | ReadonlySet<unknown> | null | undefined;

/** Loose input accepted by `buildUrl` / `navigate` (unknown values are validated at runtime). */
export interface RouteInput {
  readonly view?: string | null;
  readonly maamarId?: string | null;
  readonly seg?: number | string | null;
  readonly sub?: number | string | null;
  readonly footnote?: string | number | null;
  readonly anchor?: number | string | null;
  readonly audit?: string | null;
  readonly parallel?: string | null;
  readonly selfref?: string | null;
  readonly kushya?: string | null;
  readonly mode?: string | null;
  readonly lens?: number | string | null;
  readonly revealed?: RevealedInput;
  readonly axis?: string | null;
  readonly q?: string | null;
  readonly subtab?: string | null;
  readonly nodeId?: string | null;
  readonly fromMaamarId?: string | null;
  readonly corpus?: string | null;
  readonly themeId?: string | null;
  readonly modal?: string | null;
}

export interface NavigationInfo {
  readonly source?: string;
  readonly preserveFocus?: boolean;
  readonly [key: string]: unknown;
}

export interface RouteContext {
  navigationType: string;
  info: NavigationInfo | null;
  signal: AbortSignal;
  url: string;
}

export type RouteHandler = (route: ParsedRoute, ctx: RouteContext) => unknown;

export interface NavigateOptions {
  readonly replace?: boolean;
  readonly info?: NavigationInfo | null;
}

export interface Router {
  parse(urlOrPath?: string | URL | null, origin?: string): ParsedRoute;
  buildUrl(route?: RouteInput): string;
  isAppUrl(rawUrl: string, origin?: string): boolean;
  supportsNavigationApi(): boolean;
  start(onRoute: RouteHandler): void;
  stop(): void;
  navigate(routeOrUrl: string | RouteInput, options?: NavigateOptions): Promise<unknown>;
  getCurrentRoute(): ParsedRoute;
}

export interface RouterOptions {
  readonly basePath?: string;
}

interface UrlPatternExecResult {
  readonly pathname: {
    readonly groups?: Record<string, string | undefined>;
  };
}

interface UrlPatternInstance {
  exec(input: { pathname: string }): UrlPatternExecResult | null;
}

type UrlPatternConstructor = new (init: { pathname: string }) => UrlPatternInstance;

interface NavigateEventLike {
  readonly canIntercept: boolean;
  readonly hashChange: boolean;
  readonly downloadRequest: unknown;
  readonly formData: unknown;
  readonly destination: { readonly url: string };
  readonly navigationType: string;
  readonly info?: NavigationInfo | null;
  readonly signal: AbortSignal;
  intercept(options: {
    scroll: "manual" | "after-transition";
    focusReset: "manual" | "after-transition";
    handler: () => unknown;
  }): void;
}

interface NavigationResultLike {
  readonly committed?: Promise<unknown>;
  readonly finished?: Promise<unknown>;
}

interface NavigationApiLike {
  navigate?(
    url: string,
    options: { history: "push" | "replace"; info: NavigationInfo | null },
  ): NavigationResultLike;
  addEventListener?(type: "navigate", listener: (event: NavigateEventLike) => void): void;
  removeEventListener?(type: "navigate", listener: (event: NavigateEventLike) => void): void;
}

interface HistoryLike {
  pushState(data: unknown, unused: string, url?: string | URL | null): void;
  replaceState(data: unknown, unused: string, url?: string | URL | null): void;
}

interface LocationLike {
  readonly href: string;
  readonly origin: string;
  readonly protocol?: string;
}

interface RouterWindow {
  readonly location: LocationLike;
  readonly history?: HistoryLike;
  readonly navigation?: NavigationApiLike;
  addEventListener(type: "popstate", listener: () => void): void;
  removeEventListener(type: "popstate", listener: () => void): void;
}

interface AnchorLike {
  readonly href: string;
  hasAttribute(name: string): boolean;
  getAttribute(name: string): string | null;
}

interface ClickEventTargetLike {
  closest?(selector: string): AnchorLike | null;
}

interface ClickEventLike {
  readonly defaultPrevented: boolean;
  readonly button: number;
  readonly ctrlKey: boolean;
  readonly metaKey: boolean;
  readonly shiftKey: boolean;
  readonly altKey: boolean;
  readonly target?: ClickEventTargetLike | null;
  preventDefault(): void;
}

interface RouterDocument {
  addEventListener(type: "click", listener: (event: ClickEventLike) => void): void;
  removeEventListener(type: "click", listener: (event: ClickEventLike) => void): void;
}

interface RouterGlobal {
  readonly URLPattern?: UrlPatternConstructor;
  readonly window?: RouterWindow;
  readonly document?: RouterDocument;
}

function getRouterGlobal(): RouterGlobal {
  return globalThis;
}

export const VALID_TOPIC_SUBTABS: ReadonlySet<string> = new Set<TopicSubtab>([
  "concepts",
  "primers",
  "questions",
  "bridges",
  "meshalim",
  "lineage",
  "dynasty",
  "expounders",
  "motifs",
  "graph",
  "river",
  "node",
]);
export const VALID_STUDY_MODES: ReadonlySet<string> = new Set<StudyMode>([
  "elucidated",
  "pure",
  "kinyan",
]);
export const VALID_READING_LENSES: ReadonlySet<number> = new Set<ReadingLensLevel>([0, 1, 2, 3, 4]);
export const VALID_TOC_AXES: ReadonlySet<string> = new Set<TocAxis>([
  "parsha",
  "year",
  "occasions",
  "headers",
]);

export const STATIC_ASSET_EXT_RE =
  /\.(?:js|mjs|css|json|svg|ico|png|jpe?g|webp|webmanifest|html?|txt|xml|map|woff2?)$/i;

const POSITIVE_INT_RE = /^[1-9]\d*$/;
const SIMPLE_QUERY_VAL_RE = /^[A-Za-z0-9_.:-]+$/;
const DEFAULT_ORIGIN = "https://shem-mishmuel.slaks.net";

function safeDecode(segment: string | undefined): string {
  if (typeof segment !== "string") return "";
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

function parsePositiveInt(raw: unknown): number | null {
  if (raw === null || raw === undefined) return null;
  const s = (typeof raw === "string" ? raw : typeof raw === "number" ? String(raw) : "").trim();
  if (!POSITIVE_INT_RE.test(s)) return null;
  const n = Number(s);
  return Number.isSafeInteger(n) && n >= 1 ? n : null;
}

function parseReadingLens(raw: unknown, fallbackMode: StudyMode = "elucidated"): ReadingLensLevel {
  if (raw !== null && raw !== undefined) {
    const s = (typeof raw === "string" ? raw : typeof raw === "number" ? String(raw) : "").trim();
    if (/^[0-4]$/.test(s)) {
      return Number(s) as ReadingLensLevel;
    }
  }
  return fallbackMode === "pure" ? 0 : 3;
}

function isIterableCollection(val: unknown): val is Iterable<unknown> {
  return val instanceof Set || Array.isArray(val);
}

export function normalizeRevealedTokens(input: RevealedInput): string[] {
  if (input === null || input === undefined || input === "") return [];
  const rawItems: unknown[] =
    typeof input === "string"
      ? input.split(",")
      : isIterableCollection(input)
        ? Array.from(input)
        : [];

  let hasMavo = false;
  const segNums = new Set<number>();
  for (const raw of rawItems) {
    if (raw === null || raw === undefined) continue;
    const token = (
      typeof raw === "string" ? raw : typeof raw === "number" ? String(raw) : ""
    ).trim();
    if (!token) continue;
    if (token === "mavo") {
      hasMavo = true;
      continue;
    }
    const numStr = token.startsWith("seg-") ? token.slice(4) : token;
    const n = parsePositiveInt(numStr);
    if (n !== null) {
      segNums.add(n);
    }
  }

  const out: string[] = [];
  if (hasMavo) out.push("mavo");
  for (const n of Array.from(segNums).sort((a, b) => a - b)) {
    out.push(String(n));
  }
  return out;
}

export function serializeRevealedSet(revealedInput: RevealedInput): string {
  return normalizeRevealedTokens(revealedInput).join(",");
}

export function parseRevealedParam(raw: RevealedInput): Set<string> {
  const out = new Set<string>();
  for (const tok of normalizeRevealedTokens(raw)) {
    out.add(tok === "mavo" ? "mavo" : `seg-${tok}`);
  }
  return out;
}

function normalizeBasePath(basePath: string): string {
  if (!basePath || basePath === "/") return "";
  const withLeading = basePath.startsWith("/") ? basePath : `/${basePath}`;
  return withLeading.replace(/\/+$/, "");
}

function normalizeRelPathname(pathname: string): string {
  let clean = pathname || "/";
  if (!clean.startsWith("/")) clean = `/${clean}`;
  if (clean.length > 1) clean = clean.replace(/\/+$/, "");
  return clean || "/";
}

type RouteName =
  | "home"
  | "maamar_sub"
  | "maamar_seg"
  | "maamar"
  | "topics_subtab"
  | "topics"
  | "sources_corpus"
  | "sources"
  | "themes_item"
  | "themes";

interface RouteDef {
  readonly name: RouteName;
  readonly pattern: string;
  readonly regex: RegExp;
  readonly groups?: readonly string[];
}

interface RouteMatcher {
  readonly name: RouteName;
  exec(pathname: string): Record<string, string | undefined> | null;
}

const ROUTE_DEFS: readonly RouteDef[] = [
  { name: "home", pattern: "/", regex: /^\/$/ },
  {
    name: "maamar_sub",
    pattern: "/maamar/:maamarId/:seg/:sub",
    regex: /^\/maamar\/([^/]+)\/([^/]+)\/([^/]+)$/,
    groups: ["maamarId", "seg", "sub"],
  },
  {
    name: "maamar_seg",
    pattern: "/maamar/:maamarId/:seg",
    regex: /^\/maamar\/([^/]+)\/([^/]+)$/,
    groups: ["maamarId", "seg"],
  },
  {
    name: "maamar",
    pattern: "/maamar/:maamarId",
    regex: /^\/maamar\/([^/]+)$/,
    groups: ["maamarId"],
  },
  {
    name: "topics_subtab",
    pattern: "/topics/:subtab",
    regex: /^\/topics\/([^/]+)$/,
    groups: ["subtab"],
  },
  { name: "topics", pattern: "/topics", regex: /^\/topics$/ },
  {
    name: "sources_corpus",
    pattern: "/sources/:corpus",
    regex: /^\/sources\/([^/]+)$/,
    groups: ["corpus"],
  },
  { name: "sources", pattern: "/sources", regex: /^\/sources$/ },
  {
    name: "themes_item",
    pattern: "/themes/:themeId",
    regex: /^\/themes\/([^/]+)$/,
    groups: ["themeId"],
  },
  { name: "themes", pattern: "/themes", regex: /^\/themes$/ },
];

function buildRouteMatchers(): RouteMatcher[] {
  const UrlPatternCtor = getRouterGlobal().URLPattern;
  const hasUrlPattern = typeof UrlPatternCtor === "function";
  return ROUTE_DEFS.map((d) => {
    const up = hasUrlPattern ? new UrlPatternCtor({ pathname: d.pattern }) : null;
    return {
      name: d.name,
      exec(pathname: string): Record<string, string | undefined> | null {
        if (up !== null) {
          const res = up.exec({ pathname });
          return res ? (res.pathname.groups ?? {}) : null;
        }
        const m = d.regex.exec(pathname);
        if (!m) return null;
        const groups: Record<string, string | undefined> = {};
        (d.groups ?? []).forEach((g, idx) => {
          groups[g] = m[idx + 1];
        });
        return groups;
      },
    };
  });
}

export function createRouter(options: RouterOptions = {}): Router {
  const { basePath = "" } = options;
  const normBase = normalizeBasePath(basePath);
  const matchers = buildRouteMatchers();

  let started = false;
  let routeHandler: RouteHandler | null = null;
  let navigateListener: ((event: NavigateEventLike) => void) | null = null;
  let popstateListener: (() => void) | null = null;
  let clickListener: ((event: ClickEventLike) => void) | null = null;
  let fallbackController: AbortController | null = null;

  function defaultOrigin(): string {
    const win = getRouterGlobal().window;
    return win !== undefined ? win.location.origin : DEFAULT_ORIGIN;
  }

  function supportsNavigationApi(): boolean {
    const win = getRouterGlobal().window;
    return (
      win !== undefined &&
      typeof win.navigation?.navigate === "function" &&
      typeof win.navigation.addEventListener === "function" &&
      win.location.protocol !== "file:"
    );
  }

  function stripBase(pathname: string): string | null {
    const full = pathname || "/";
    if (!normBase) return normalizeRelPathname(full);
    if (full === normBase || full === `${normBase}/`) return "/";
    if (full.startsWith(`${normBase}/`)) {
      return normalizeRelPathname(full.slice(normBase.length));
    }
    return null;
  }

  function isAppUrl(rawUrl: string, origin = defaultOrigin()): boolean {
    try {
      const url = new URL(rawUrl, origin);
      if (url.origin !== origin) return false;
      const rel = stripBase(url.pathname);
      if (rel === null) return false;
      if (rel === "/data" || rel.startsWith("/data/")) return false;
      if (STATIC_ASSET_EXT_RE.test(rel)) return false;
      return true;
    } catch {
      return false;
    }
  }

  function parse(urlOrPath?: string | URL | null, origin = defaultOrigin()): ParsedRoute {
    const url = urlOrPath instanceof URL ? urlOrPath : new URL(urlOrPath || "/", origin);
    const params = url.searchParams;
    const relPath = stripBase(url.pathname);

    const modalParam = params.get("modal");
    const modal = modalParam === "provenance" ? "provenance" : null;
    const rawQ = params.get("q");
    const q = rawQ && rawQ.trim() !== "" ? rawQ : "";

    const baseRoute: ParsedRoute = {
      view: "reader",
      maamarId: null,
      seg: null,
      sub: null,
      footnote: null,
      anchor: null,
      audit: null,
      parallel: null,
      selfref: null,
      kushya: null,
      mode: "elucidated",
      lens: 3,
      revealed: [],
      axis: "parsha",
      q: "",
      subtab: "concepts",
      nodeId: null,
      fromMaamarId: null,
      corpus: "all",
      themeId: null,
      modal,
      isUnknownPath: false,
    };

    if (relPath === null) {
      return { ...baseRoute, isUnknownPath: true };
    }

    let matchedName: RouteName | null = null;
    let matchedGroups: Record<string, string | undefined> | null = null;
    for (const m of matchers) {
      const g = m.exec(relPath);
      if (!g) continue;
      if (m.name === "maamar_sub") {
        const s = parsePositiveInt(safeDecode(g["seg"]));
        const sub = parsePositiveInt(safeDecode(g["sub"]));
        if (s === null || sub === null) continue;
      } else if (m.name === "maamar_seg") {
        const s = parsePositiveInt(safeDecode(g["seg"]));
        if (s === null) continue;
      } else if (m.name === "topics_subtab") {
        const st = safeDecode(g["subtab"]);
        if (!VALID_TOPIC_SUBTABS.has(st)) continue;
      }
      matchedName = m.name;
      matchedGroups = g;
      break;
    }

    if (matchedName === null || matchedGroups === null) {
      return { ...baseRoute, isUnknownPath: true };
    }

    if (matchedName === "topics" || matchedName === "topics_subtab") {
      const decodedSub = matchedName === "topics_subtab" ? safeDecode(matchedGroups["subtab"]) : "concepts";
      const subtab: TopicSubtab = VALID_TOPIC_SUBTABS.has(decodedSub)
        ? (decodedSub as TopicSubtab)
        : "concepts";
      const rawNodeId = params.get("id")?.trim() || "";
      const rawFrom = params.get("from")?.trim() || "";
      return {
        ...baseRoute,
        view: "topics",
        subtab,
        nodeId: subtab === "node" && rawNodeId ? rawNodeId : null,
        fromMaamarId: subtab === "node" && rawFrom ? rawFrom : null,
        q,
      };
    }

    if (matchedName === "sources" || matchedName === "sources_corpus") {
      const corpus =
        matchedName === "sources_corpus" ? safeDecode(matchedGroups["corpus"]) || "all" : "all";
      return {
        ...baseRoute,
        view: "sources",
        corpus,
        q,
      };
    }

    if (matchedName === "themes" || matchedName === "themes_item") {
      const themeId =
        matchedName === "themes_item" ? safeDecode(matchedGroups["themeId"]) || null : null;
      return {
        ...baseRoute,
        view: "themes",
        themeId,
      };
    }

    // Reader routes ("home", "maamar", "maamar_seg", "maamar_sub")
    const maamarId = matchedGroups["maamarId"] ? safeDecode(matchedGroups["maamarId"]) : null;
    const seg = matchedGroups["seg"] ? parsePositiveInt(safeDecode(matchedGroups["seg"])) : null;
    const sub = matchedGroups["sub"] ? parsePositiveInt(safeDecode(matchedGroups["sub"])) : null;

    const rawFootnote = params.get("footnote")?.trim() || "";
    const rawAudit = params.get("audit")?.trim() || "";
    const rawParallel = params.get("parallel")?.trim() || "";
    const rawSelfref = params.get("selfref")?.trim() || "";
    const footnote = rawFootnote || null;
    const anchor = footnote ? parsePositiveInt(params.get("anchor")) : null;
    const audit = footnote ? null : rawAudit || null;
    const parallel = footnote || audit ? null : rawParallel || null;
    const selfref = footnote || audit || parallel ? null : rawSelfref || null;
    const kushya = params.get("kushya")?.trim() || null;

    const rawMode = params.get("mode")?.trim() || "elucidated";
    const mode: StudyMode = VALID_STUDY_MODES.has(rawMode) ? (rawMode as StudyMode) : "elucidated";
    const lens = parseReadingLens(params.get("lens"), mode);

    const revealed = normalizeRevealedTokens(params.get("revealed") || "");

    const rawAxis = params.get("axis")?.trim() || "parsha";
    const axis: TocAxis = VALID_TOC_AXES.has(rawAxis) ? (rawAxis as TocAxis) : "parsha";

    return {
      ...baseRoute,
      view: "reader",
      maamarId,
      seg,
      sub,
      footnote,
      anchor,
      audit,
      parallel,
      selfref,
      kushya,
      mode,
      lens,
      revealed,
      axis,
      q,
    };
  }

  function hasNonEmptyRevealed(revealed: RevealedInput): boolean {
    if (revealed === null || revealed === undefined || revealed === "") return false;
    if (typeof revealed === "string") return revealed.trim() !== "";
    if (Array.isArray(revealed)) return revealed.length > 0;
    if (revealed instanceof Set) return revealed.size > 0;
    return true;
  }

  function hasFootnoteValue(val: string | number | null | undefined): boolean {
    if (val === null || val === undefined || val === "") return false;
    if (typeof val === "number") return val !== 0 && Number.isFinite(val);
    return true;
  }

  function buildUrl(route: RouteInput = {}): string {
    const view: RouteView =
      route.view === "topics" || route.view === "sources" || route.view === "themes"
        ? route.view
        : "reader";

    let pathname = "/";
    const qVal = typeof route.q === "string" && route.q.trim() !== "" ? route.q : null;
    const hasModal = route.modal === "provenance";

    if (view === "topics") {
      const subtab: TopicSubtab =
        typeof route.subtab === "string" && VALID_TOPIC_SUBTABS.has(route.subtab)
          ? (route.subtab as TopicSubtab)
          : "concepts";
      pathname = subtab === "concepts" ? "/topics" : `/topics/${encodeURIComponent(subtab)}`;
      const nodeIdVal =
        subtab === "node" && typeof route.nodeId === "string" && route.nodeId.trim() !== ""
          ? route.nodeId.trim()
          : null;
      const fromVal =
        subtab === "node" && typeof route.fromMaamarId === "string" && route.fromMaamarId.trim() !== ""
          ? route.fromMaamarId.trim()
          : null;
      if (qVal === null && !hasModal && nodeIdVal === null && fromVal === null) {
        return `${normBase}${pathname}` || "/";
      }
      const params = new URLSearchParams();
      if (nodeIdVal !== null) params.set("id", nodeIdVal);
      if (fromVal !== null) params.set("from", fromVal);
      if (qVal !== null) params.set("q", qVal);
      if (hasModal) params.set("modal", "provenance");
      const search = params.toString();
      const fullPath = `${normBase}${pathname}` || "/";
      return search ? `${fullPath}?${search}` : fullPath;
    }

    if (view === "sources") {
      const corpus = route.corpus && route.corpus !== "all" ? route.corpus : "all";
      pathname = corpus === "all" ? "/sources" : `/sources/${encodeURIComponent(corpus)}`;
      if (qVal === null && !hasModal) {
        return `${normBase}${pathname}` || "/";
      }
      const params = new URLSearchParams();
      if (qVal !== null) params.set("q", qVal);
      if (hasModal) params.set("modal", "provenance");
      const search = params.toString();
      const fullPath = `${normBase}${pathname}` || "/";
      return search ? `${fullPath}?${search}` : fullPath;
    }

    if (view === "themes") {
      pathname = route.themeId ? `/themes/${encodeURIComponent(route.themeId)}` : "/themes";
      const fullPath = `${normBase}${pathname}` || "/";
      return hasModal ? `${fullPath}?modal=provenance` : fullPath;
    }

    const maamarId = route.maamarId ? route.maamarId : null;
    const seg = parsePositiveInt(route.seg);
    const sub = seg !== null ? parsePositiveInt(route.sub) : null;

    if (maamarId !== null) {
      pathname = `/maamar/${encodeURIComponent(maamarId)}`;
      if (seg !== null) {
        pathname += `/${String(seg)}`;
        if (sub !== null) {
          pathname += `/${String(sub)}`;
        }
      }
    }

    const effectiveMode: StudyMode =
      typeof route.mode === "string" && VALID_STUDY_MODES.has(route.mode)
        ? (route.mode as StudyMode)
        : "elucidated";
    const hasMode = effectiveMode !== "elucidated";
    const parsedLens: ReadingLensLevel =
      route.lens !== undefined && route.lens !== null
        ? parseReadingLens(route.lens, effectiveMode)
        : effectiveMode === "pure"
          ? 0
          : 3;
    const defaultLensForMode: ReadingLensLevel = effectiveMode === "pure" ? 0 : 3;
    const hasLens = VALID_READING_LENSES.has(parsedLens) && parsedLens !== defaultLensForMode;
    const axisVal =
      typeof route.axis === "string" && route.axis !== "parsha" && VALID_TOC_AXES.has(route.axis)
        ? route.axis
        : null;
    const mayHaveRevealed = hasNonEmptyRevealed(route.revealed);
    const hasFn = hasFootnoteValue(route.footnote);

    if (
      !hasFn &&
      !route.audit &&
      !route.parallel &&
      !route.selfref &&
      !route.kushya &&
      !hasMode &&
      !hasLens &&
      !mayHaveRevealed &&
      axisVal === null &&
      qVal === null &&
      !hasModal
    ) {
      return `${normBase}${pathname}` || "/";
    }

    if (
      !route.kushya &&
      !hasMode &&
      !hasLens &&
      !mayHaveRevealed &&
      axisVal === null &&
      qVal === null &&
      !hasModal
    ) {
      const baseFull = `${normBase}${pathname}` || "/";
      if (hasFn) {
        const fn = String(route.footnote);
        if (SIMPLE_QUERY_VAL_RE.test(fn)) {
          const anchorIdx = parsePositiveInt(route.anchor);
          return anchorIdx !== null
            ? `${baseFull}?footnote=${fn}&anchor=${String(anchorIdx)}`
            : `${baseFull}?footnote=${fn}`;
        }
      } else if (route.audit) {
        if (SIMPLE_QUERY_VAL_RE.test(route.audit)) {
          return `${baseFull}?audit=${route.audit}`;
        }
      } else if (route.parallel) {
        if (SIMPLE_QUERY_VAL_RE.test(route.parallel)) {
          return `${baseFull}?parallel=${route.parallel}`;
        }
      } else if (route.selfref) {
        if (SIMPLE_QUERY_VAL_RE.test(route.selfref)) {
          return `${baseFull}?selfref=${route.selfref}`;
        }
      }
    }

    const params = new URLSearchParams();
    if (hasFn) {
      params.set("footnote", String(route.footnote));
      const anchorIdx = parsePositiveInt(route.anchor);
      if (anchorIdx !== null) {
        params.set("anchor", String(anchorIdx));
      }
    } else if (route.audit) {
      params.set("audit", route.audit);
    } else if (route.parallel) {
      params.set("parallel", route.parallel);
    } else if (route.selfref) {
      params.set("selfref", route.selfref);
    }
    if (route.kushya) {
      params.set("kushya", route.kushya);
    }
    if (hasMode) {
      params.set("mode", effectiveMode);
    }
    if (hasLens) {
      params.set("lens", String(parsedLens));
    }
    if (mayHaveRevealed) {
      const revStr = serializeRevealedSet(route.revealed);
      if (revStr) {
        params.set("revealed", revStr);
      }
    }
    if (axisVal !== null) {
      params.set("axis", axisVal);
    }
    if (qVal !== null) {
      params.set("q", qVal);
    }
    if (hasModal) {
      params.set("modal", "provenance");
    }

    const search = params.toString();
    const fullPath = `${normBase}${pathname}` || "/";
    return search ? `${fullPath}?${search}` : fullPath;
  }

  function invokeFallbackRoute(
    urlStr: string,
    navigationType: string,
    info: NavigationInfo | null = null,
  ): unknown {
    if (!routeHandler) return undefined;
    if (fallbackController) {
      fallbackController.abort();
    }
    fallbackController = new AbortController();
    const parsed = parse(urlStr);
    return routeHandler(parsed, {
      navigationType,
      info,
      signal: fallbackController.signal,
      url: urlStr,
    });
  }

  /**
   * Run the fallback route handler and always settle: synchronous throws and async
   * rejections are both swallowed (the executor runs synchronously, so ordering is
   * unchanged). Without this, a rejecting handler during `popstate` surfaced as an
   * unhandled promise rejection.
   */
  function runFallbackRoute(
    urlStr: string,
    navigationType: string,
    info: NavigationInfo | null = null,
  ): Promise<unknown> {
    return new Promise((resolve) => {
      resolve(invokeFallbackRoute(urlStr, navigationType, info));
    }).catch(() => undefined);
  }

  function start(onRoute: RouteHandler): void {
    stop();
    routeHandler = onRoute;
    started = true;

    const g = getRouterGlobal();
    const win = g.window;

    if (supportsNavigationApi() && win?.navigation?.addEventListener) {
      navigateListener = (event: NavigateEventLike) => {
        if (
          !event.canIntercept ||
          event.hashChange ||
          event.downloadRequest !== null ||
          event.formData !== null
        ) {
          return;
        }
        if (!isAppUrl(event.destination.url)) return;

        const parsed = parse(event.destination.url);
        const info = event.info ?? null;
        const preserveFocus =
          (info?.preserveFocus ?? false) ||
          info?.source === "scroll-sync" ||
          info?.source === "search-input" ||
          info?.source === "reveal";

        event.intercept({
          scroll: "manual",
          focusReset: preserveFocus ? "manual" : "after-transition",
          handler: () =>
            onRoute(parsed, {
              navigationType: event.navigationType,
              info,
              signal: event.signal,
              url: event.destination.url,
            }),
        });
      };
      win.navigation.addEventListener("navigate", navigateListener);
      return;
    }

    // History API + RegExp fallback for browsers without window.navigation
    if (win !== undefined) {
      popstateListener = () => {
        void runFallbackRoute(win.location.href, "traverse", null);
      };
      win.addEventListener("popstate", popstateListener);
    }
    const doc = g.document;
    if (doc !== undefined) {
      clickListener = (e: ClickEventLike) => {
        if (
          e.defaultPrevented ||
          e.button !== 0 ||
          e.ctrlKey ||
          e.metaKey ||
          e.shiftKey ||
          e.altKey
        ) {
          return;
        }
        const anchor = e.target?.closest?.("a[href]") ?? null;
        if (!anchor) return;
        if (anchor.hasAttribute("download")) return;
        const tgt = anchor.getAttribute("target");
        if (tgt && tgt !== "_self") return;
        if (!isAppUrl(anchor.href)) return;
        e.preventDefault();
        void navigate(anchor.href, { replace: false });
      };
      doc.addEventListener("click", clickListener);
    }
  }

  function stop(): void {
    const g = getRouterGlobal();
    const win = g.window;
    const doc = g.document;
    if (navigateListener && win?.navigation?.removeEventListener) {
      win.navigation.removeEventListener("navigate", navigateListener);
    }
    if (popstateListener && win !== undefined) {
      win.removeEventListener("popstate", popstateListener);
    }
    if (clickListener && doc !== undefined) {
      doc.removeEventListener("click", clickListener);
    }
    if (fallbackController) {
      fallbackController.abort();
      fallbackController = null;
    }
    navigateListener = null;
    popstateListener = null;
    clickListener = null;
    routeHandler = null;
    started = false;
  }

  function navigate(routeOrUrl: string | RouteInput, options: NavigateOptions = {}): Promise<unknown> {
    const { replace = false, info = null } = options;
    const href = typeof routeOrUrl === "string" ? routeOrUrl : buildUrl(routeOrUrl);
    const win = getRouterGlobal().window;
    if (win === undefined) {
      return Promise.resolve();
    }
    const targetUrl = new URL(href, win.location.origin);

    if (
      (info?.source === "scroll-sync" || info?.source === "search-input") &&
      targetUrl.href === win.location.href
    ) {
      return Promise.resolve();
    }

    const navTarget = targetUrl.pathname + targetUrl.search;

    if (supportsNavigationApi() && started && win.navigation?.navigate) {
      try {
        const res = win.navigation.navigate(navTarget, {
          history: replace ? "replace" : "push",
          info,
        });
        res.committed?.catch(() => undefined);
        return res.finished ? res.finished.catch(() => undefined) : Promise.resolve();
      } catch {
        // Fall through to History API if navigate() throws in restricted contexts
      }
    }

    if (win.history) {
      win.history[replace ? "replaceState" : "pushState"](null, "", navTarget);
    }
    // Wrap in a promise executor so a handler that throws synchronously is swallowed exactly
    // like an async rejection (matching the Navigation API path, where `finished` rejects).
    return runFallbackRoute(targetUrl.href, replace ? "replace" : "push", info);
  }

  function getCurrentRoute(): ParsedRoute {
    const win = getRouterGlobal().window;
    if (win === undefined) return parse("/");
    return parse(win.location.href);
  }

  return {
    parse,
    buildUrl,
    isAppUrl,
    supportsNavigationApi,
    start,
    stop,
    navigate,
    getCurrentRoute,
  };
}
