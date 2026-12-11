import { memo, useDeferredValue, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { findFullTextMatch, stripDiacriticsOnly } from "../../../search-matcher.js";
import { prefetchAllMaamarim } from "../../data/queries.ts";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Maamar } from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";

interface SearchMatchItem {
  readonly key: string;
  readonly score: number;
  readonly maamarId: string;
  readonly titleHe: string;
  readonly segIndex: number;
  readonly hasLeadingEllipsis: boolean;
  readonly before: string;
  readonly hit: string;
  readonly after: string;
  readonly hasTrailingEllipsis: boolean;
}

export const SearchModal = memo(function SearchModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const flatTocList = useAppSelector((s) => s.flatTocList);
  const maamarCache = useAppSelector((s) => s.maamarCache);

  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query);
  const [loadedAll, setLoadedAll] = useState(() =>
    flatTocList.every((e) => Boolean(maamarCache[e.maamar_id])),
  );
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";
  const corpusReady = loadedAll || flatTocList.every((e) => Boolean(maamarCache[e.maamar_id]));

  useEffect(() => {
    const timer = window.setTimeout(() => {
      inputRef.current?.focus();
    }, 40);
    return () => {
      window.clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    let active = true;
    const isAborted = (): boolean => !active;
    const actions = getAppBridgeActions();
    const missing = flatTocList.filter((e) => !maamarCache[e.maamar_id]);
    if (missing.length === 0) {
      return;
    }

    const loadAll = async (): Promise<void> => {
      const total = missing.length;
      setProgress({ done: 0, total });
      let pendingBatch: [string, Maamar][] = [];
      const flushBatch = (): void => {
        if (pendingBatch.length === 0) return;
        const batch = pendingBatch;
        pendingBatch = [];
        if (actions.cacheMaamarBatch) {
          actions.cacheMaamarBatch(batch);
        } else {
          for (const [id, loaded] of batch) {
            actions.cacheMaamar?.(id, loaded);
          }
        }
      };
      await prefetchAllMaamarim(missing, {
        concurrency: 12,
        isAborted,
        onLoaded: (id, loaded) => {
          pendingBatch.push([id, loaded]);
          if (pendingBatch.length >= 24) {
            flushBatch();
          }
        },
        onProgress: (done, count) => {
          if (done % 12 === 0 || done === count) {
            setProgress({ done, total: count });
          }
        },
      });
      flushBatch();
      if (!isAborted()) {
        setLoadedAll(true);
        setProgress(null);
      }
    };

    void loadAll();
    return () => {
      active = false;
    };
    // Only kick off corpus preloading on mount / TOC load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flatTocList]);

  const topMatches = useMemo<readonly SearchMatchItem[]>(() => {
    if (!corpusReady) return [];
    const rawQ = deferredQuery.trim();
    if (rawQ.length < 2) return [];

    const matches: SearchMatchItem[] = [];
    for (const entry of flatTocList) {
      const m = maamarCache[entry.maamar_id];
      if (!m) continue;
      for (const seg of m.segments) {
        const rawText = seg.source_raw || "";
        const hitInfo = findFullTextMatch(rawText, rawQ);
        if (hitInfo) {
          const start = Math.max(0, hitInfo.matchStart - 45);
          const end = Math.min(rawText.length, hitInfo.matchEnd + 75);
          matches.push({
            key: `${m.maamar_id}-${String(seg.seg_index)}-${String(hitInfo.matchStart)}`,
            score: hitInfo.score,
            maamarId: m.maamar_id,
            titleHe: m.title.header_he,
            segIndex: seg.seg_index,
            hasLeadingEllipsis: start > 0,
            before: stripDiacriticsOnly(rawText.slice(start, hitInfo.matchStart)),
            hit: stripDiacriticsOnly(rawText.slice(hitInfo.matchStart, hitInfo.matchEnd)),
            after: stripDiacriticsOnly(rawText.slice(hitInfo.matchEnd, end)),
            hasTrailingEllipsis: end < rawText.length,
          });
        }
      }
    }
    matches.sort((a, b) => b.score - a.score);
    return matches.slice(0, 80);
  }, [corpusReady, deferredQuery, flatTocList, maamarCache]);

  const actions = getAppBridgeActions();
  const trimmedQ = query.trim();
  const statusText = progress
    ? dict.searchLoadingCorpus(progress.done, progress.total)
    : corpusReady && trimmedQ.length >= 2
      ? topMatches.length > 0
        ? dict.searchResultCount(topMatches.length)
        : dict.searchNoResults
      : "";

  return (
    <>
      <input
        ref={inputRef}
        type="search"
        id="fulltext-search-input"
        className="search-modal-input"
        dir={dir}
        placeholder={dict.searchModalPlaceholder}
        autoComplete="off"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
        }}
      />
      <div id="fulltext-search-status" className="toc-meta-mini" dir={dir} style={{ marginBottom: "0.65rem" }}>
        {statusText}
      </div>
      <div id="fulltext-search-results" className="search-results-list">
        {topMatches.map((r) => {
          const href = actions.buildMaamarUrl
            ? actions.buildMaamarUrl(r.maamarId, { seg: r.segIndex })
            : `/maamar/${encodeURIComponent(r.maamarId)}/${String(r.segIndex)}`;
          return (
            <a key={r.key} className="search-result-card" href={href} data-search-jump="1">
              <div className="search-result-meta" dir="rtl">
                {r.titleHe} · {isEn ? `Seg. ${String(r.segIndex)}` : intToGematria(r.segIndex)}
              </div>
              <div className="search-result-snippet" dir="rtl">
                {r.hasLeadingEllipsis ? "..." : ""}
                {r.before}
                <mark>{r.hit}</mark>
                {r.after}
                {r.hasTrailingEllipsis ? "..." : ""}
              </div>
            </a>
          );
        })}
      </div>
    </>
  );
});
