/**
 * Type declarations for `router.js` (Navigation API + `URLPattern` path router
 * with a History API / RegExp fallback).
 *
 * The tsconfig deliberately omits the DOM lib, so the browser surfaces the
 * router touches (`window.navigation`, `history`, click events) are described
 * structurally by whatever the caller installs on `globalThis`.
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

export type RevealedInput = string | readonly unknown[] | ReadonlySet<unknown> | null | undefined;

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

export const VALID_TOPIC_SUBTABS: ReadonlySet<string>;
export const VALID_STUDY_MODES: ReadonlySet<string>;
export const VALID_READING_LENSES: ReadonlySet<number>;
export const VALID_TOC_AXES: ReadonlySet<string>;
export const STATIC_ASSET_EXT_RE: RegExp;

export function normalizeRevealedTokens(input: RevealedInput): string[];
export function serializeRevealedSet(revealedInput: RevealedInput): string;
export function parseRevealedParam(raw: RevealedInput): Set<string>;
export function createRouter(options?: RouterOptions): Router;
