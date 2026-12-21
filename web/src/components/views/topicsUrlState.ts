import { useCallback, useSyncExternalStore } from "react";
import type { TopicsDensityMode, TopicsSortMode } from "./topicsGroupingHelpers.ts";

export type { TopicsDensityMode, TopicsSortMode };

const TOPICS_PARAMS_EVENT = "sm-topics-params-change";

function subscribeTopicsParams(onChange: () => void): () => void {
  if (typeof window === "undefined") return () => undefined;
  window.addEventListener("popstate", onChange);
  window.addEventListener(TOPICS_PARAMS_EVENT, onChange);
  return () => {
    window.removeEventListener("popstate", onChange);
    window.removeEventListener(TOPICS_PARAMS_EVENT, onChange);
  };
}

function getSearchSnapshot(): string {
  if (typeof window === "undefined") return "";
  return `${window.location.pathname}${window.location.search}`;
}

function getServerSearchSnapshot(): string {
  return "";
}

function writeTopicsQueryParam(updates: Readonly<Record<string, string | null>>): void {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  let changed = false;
  for (const [k, v] of Object.entries(updates)) {
    const prev = url.searchParams.get(k);
    if (v === null || v === "") {
      if (prev !== null) {
        url.searchParams.delete(k);
        changed = true;
      }
    } else if (prev !== v) {
      url.searchParams.set(k, v);
      changed = true;
    }
  }
  if (!changed) return;
  window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  window.dispatchEvent(new Event(TOPICS_PARAMS_EVENT));
}

function parseSortMode(raw: string | null): TopicsSortMode {
  if (raw === "count" || raw === "alpha" || raw === "chrono") return raw;
  return "default";
}

function parseDensityMode(raw: string | null): TopicsDensityMode {
  return raw === "compact" ? "compact" : "detailed";
}

export interface TopicsViewParamsState {
  readonly groupBy: string;
  readonly activeCat: string | null;
  readonly sortBy: TopicsSortMode;
  readonly density: TopicsDensityMode;
  readonly setGroupBy: (next: string) => void;
  readonly setActiveCat: (next: string | null) => void;
  readonly setGroupAndCat: (group: string, cat: string | null) => void;
  readonly setSortBy: (next: TopicsSortMode) => void;
  readonly setDensity: (next: TopicsDensityMode) => void;
  readonly resetCategoryAndSort: () => void;
}

/**
 * URL-synced state for `/topics` grouping, category filter, sort, and density.
 * Uses `useSyncExternalStore` + `history.replaceState` so links stay bookmarkable
 * and Back/Forward navigation never fights React state.
 */
export function useTopicsViewParams(
  defaultGroup: string,
  validGroups: readonly string[],
  paramPrefix = "",
): TopicsViewParamsState {
  const snapshot = useSyncExternalStore(
    subscribeTopicsParams,
    getSearchSnapshot,
    getServerSearchSnapshot,
  );

  const qIdx = snapshot.indexOf("?");
  const params = new URLSearchParams(qIdx >= 0 ? snapshot.slice(qIdx + 1) : "");

  const gKey = paramPrefix !== "" ? `${paramPrefix}group` : "group";
  const cKey = paramPrefix !== "" ? `${paramPrefix}cat` : "cat";
  const sKey = paramPrefix !== "" ? `${paramPrefix}sort` : "sort";
  const dKey = paramPrefix !== "" ? `${paramPrefix}density` : "density";

  const rawGroup = params.get(gKey);
  const groupBy = rawGroup !== null && validGroups.includes(rawGroup) ? rawGroup : defaultGroup;
  const rawCat = params.get(cKey);
  const activeCat = rawCat !== null && rawCat !== "" ? rawCat : null;
  const sortBy = parseSortMode(params.get(sKey));
  const density = parseDensityMode(params.get(dKey));

  const setGroupBy = useCallback(
    (next: string): void => {
      writeTopicsQueryParam({
        [gKey]: next === defaultGroup ? null : next,
        [cKey]: null,
      });
    },
    [cKey, defaultGroup, gKey],
  );

  const setActiveCat = useCallback(
    (next: string | null): void => {
      writeTopicsQueryParam({ [cKey]: next });
    },
    [cKey],
  );

  const setGroupAndCat = useCallback(
    (group: string, cat: string | null): void => {
      writeTopicsQueryParam({
        [gKey]: group === defaultGroup ? null : group,
        [cKey]: cat,
      });
    },
    [cKey, defaultGroup, gKey],
  );

  const setSortBy = useCallback(
    (next: TopicsSortMode): void => {
      writeTopicsQueryParam({ [sKey]: next === "default" ? null : next });
    },
    [sKey],
  );

  const setDensity = useCallback(
    (next: TopicsDensityMode): void => {
      writeTopicsQueryParam({ [dKey]: next === "detailed" ? null : next });
    },
    [dKey],
  );

  const resetCategoryAndSort = useCallback((): void => {
    writeTopicsQueryParam({ [cKey]: null, [sKey]: null });
  }, [cKey, sKey]);

  return {
    groupBy,
    activeCat,
    sortBy,
    density,
    setGroupBy,
    setActiveCat,
    setGroupAndCat,
    setSortBy,
    setDensity,
    resetCategoryAndSort,
  };
}
