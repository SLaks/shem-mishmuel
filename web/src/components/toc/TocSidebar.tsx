import {
  memo,
  useCallback,
  useDeferredValue,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  type ReactNode,
} from "react";
import { matchesQuery } from "../../../search-matcher.js";
import { getBookmarks, getLearnedSet } from "../../../study-store.js";
import {
  OCCASION_BUCKET_LABELS_EN,
  SECTION_LABELS_EN,
  eraLabelUi,
  formatHebrewYearDisplay,
  formatOccasionUi,
  getUiDir,
  getUiStrings,
  sectionTitleUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { classifyMaamarTimeBucket } from "../../reader/engineAdapters.ts";
import type {
  TocAxis,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import { BookmarkIcon, CheckIcon, CloseIcon } from "../common/Icons.tsx";

const MOBILE_BREAKPOINT = 980;

function matchesTocQuery(entry: TocEntry, q: string): boolean {
  if (q === "") return true;
  return matchesQuery(
    [
      entry.header_he,
      entry.dibur_hamatchil_he,
      entry.one_line_summary_he ?? "",
      entry.year_he ?? "",
      formatHebrewYearDisplay(entry.year_he ?? ""),
      entry.year_numeric !== undefined ? String(entry.year_numeric) : "",
      entry.occasion_label_he,
      entry.section_id ?? "",
      entry.section_title_he ?? "",
      entry.section_id !== undefined ? SECTION_LABELS_EN[entry.section_id] ?? "" : "",
    ],
    q,
    { domain: "sefer" },
  );
}

function CollapseChevron(): ReactNode {
  return (
    <svg
      className="toc-collapse-chevron"
      width="14"
      height="14"
      viewBox="0 0 16 16"
      aria-hidden="true"
    >
      <path
        d="M4 6l4 4 4-4"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

interface MaamarLinkProps {
  readonly entry: TocEntry;
  readonly uiLang: UiLang;
  readonly isActive: boolean;
  readonly href: string;
  readonly bookmarked: boolean;
  readonly learned: boolean;
  readonly onLinkClick: () => void;
  readonly onPrefetch: (maamarId: string) => void;
}

function renderTocOccasion(
  uiLang: UiLang,
  labelHe: string,
  yearNum: number | null | undefined,
  yearHe: string,
): ReactNode {
  const dispYearHe = formatHebrewYearDisplay(yearHe);
  const formatted = formatOccasionUi(uiLang, labelHe, yearNum, dispYearHe);
  if (uiLang === "en" && dispYearHe !== "") {
    const prefix = `${dispYearHe} · `;
    if (formatted.startsWith(prefix)) {
      return (
        <>
          <bdi dir="rtl">{dispYearHe}</bdi>
          {" · "}
          <bdi dir="ltr">{formatted.slice(prefix.length)}</bdi>
        </>
      );
    }
    if (formatted === `Year ${dispYearHe}`) {
      return (
        <>
          {"Year "}
          <bdi dir="rtl">{dispYearHe}</bdi>
        </>
      );
    }
  }
  return formatted;
}

const TocMaamarLink = memo(function TocMaamarLink({
  entry,
  uiLang,
  isActive,
  href,
  bookmarked,
  learned,
  onLinkClick,
  onPrefetch,
}: MaamarLinkProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const timeBucket = classifyMaamarTimeBucket(entry);
  return (
    <a
      className={`toc-maamar-btn${isActive ? " active" : ""}`}
      data-mid={entry.maamar_id}
      href={href}
      aria-current={isActive ? "page" : undefined}
      onClick={onLinkClick}
      onPointerEnter={() => { onPrefetch(entry.maamar_id); }}
      onFocus={() => { onPrefetch(entry.maamar_id); }}
    >
      <div className="toc-maamar-top" dir={dir}>
        <span className="toc-occ-pill" dir={dir}>
          {renderTocOccasion(
            uiLang,
            entry.occasion_label_he,
            entry.year_numeric,
            entry.year_he ?? "",
          )}
        </span>
        {(learned || bookmarked) && (
          <span className="toc-status-badges">
            {learned && (
              <span className="toc-learned-mark" title={dict.learnedBadge}>
                <CheckIcon size={12} />
              </span>
            )}
            {bookmarked && (
              <span className="toc-bookmark-mark" title={dict.bookmarkBtn}>
                <BookmarkIcon size={12} />
              </span>
            )}
          </span>
        )}
        <span
          className={`toc-time-pill bucket-${timeBucket}`}
          data-time-bucket={timeBucket}
          dir={dir}
        >
          {dict.tocTimeBucket(timeBucket)}
        </span>
        <span className="toc-meta-mini" dir={dir}>
          {dict.tocItemMeta(
            Math.max(1, Math.round(entry.stats.estimated_minutes)),
            entry.stats.citation_count,
          )}
        </span>
      </div>
      <div className="toc-maamar-header" dir="rtl">
        {entry.header_he}
      </div>
      <div className="toc-maamar-dh" dir={dir}>
        <span dir={dir}>{dict.tocDhPrefix}</span>{" "}
        <bdi dir="rtl">{entry.dibur_hamatchil_he}</bdi>
      </div>
    </a>
  );
});

export const TocSidebar = memo(function TocSidebar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const activeView = useAppSelector((s) => s.activeView);
  const studyMode = useAppSelector((s) => s.studyMode);
  const readingLens = useAppSelector((s) => s.readingLens);
  const toc = useAppSelector((s) => s.toc);
  const flatTocList = useAppSelector((s) => s.flatTocList);
  const tocById = useAppSelector((s) => s.tocById);
  const tocAxis = useAppSelector((s) => s.tocAxis);
  const tocQuery = useAppSelector((s) => s.tocQuery);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);
  const continueReading = useAppSelector((s) => s.continueReading);
  const expandedTocGroups = useAppSelector((s) => s.expandedTocGroups);
  const studyRevision = useAppSelector((s) => s.studyRevision);
  const actionsReady = useAppSelector((s) => s.actionsReady);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const treeRef = useRef<HTMLDivElement | null>(null);
  const lastHeaderHRef = useRef<number>(-1);

  const deferredQuery = useDeferredValue(tocQuery);
  const q = deferredQuery.trim().toLowerCase();
  const isSearchActive = q !== "";

  // Derive learned + bookmarked sets once per studyRevision (instead of per-item localStorage reads)
  const learnedMaamarIds = useMemo(
    () => (studyRevision >= 0 ? getLearnedSet() : new Set<string>()),
    [studyRevision],
  );
  const bookmarkedMaamarIds = useMemo(() => {
    const ids = new Set<string>();
    if (studyRevision >= 0) {
      for (const bm of getBookmarks()) {
        ids.add(bm.maamarId);
      }
    }
    return ids;
  }, [studyRevision]);

  const lastRead = continueReading;
  const lastReadEntry =
    lastRead !== null &&
    lastRead.maamarId !== "" &&
    lastRead.maamarId !== currentMaamarId
      ? tocById[lastRead.maamarId]
      : undefined;

  const syncStickyOffsets = useCallback((): void => {
    const container = treeRef.current;
    if (container === null) return;
    const firstHeader = container.querySelector<HTMLElement>(
      ".toc-section-block:not(.collapsed) > .toc-section-header",
    );
    const rawH = firstHeader ? Math.round(firstHeader.getBoundingClientRect().height) : 42;
    const nextH = rawH > 0 ? rawH : 42;
    if (nextH !== lastHeaderHRef.current) {
      lastHeaderHRef.current = nextH;
      container.style.setProperty("--toc-section-header-h", `${String(nextH)}px`);
    }
  }, []);

  useLayoutEffect(() => {
    syncStickyOffsets();
  }, [syncStickyOffsets, toc, tocAxis, q, expandedTocGroups, uiLang]);

  useEffect(() => {
    const container = treeRef.current;
    if (container === null || typeof ResizeObserver === "undefined") return;
    const obs = new ResizeObserver(() => {
      syncStickyOffsets();
    });
    obs.observe(container);
    return () => {
      obs.disconnect();
    };
  }, [syncStickyOffsets]);

  const handleMaamarLinkClick = useCallback((): void => {
    if (window.innerWidth <= MOBILE_BREAKPOINT) {
      actions.closeMobileToc?.();
    }
  }, [actions]);

  const handlePrefetch = useCallback(
    (maamarId: string): void => {
      actions.prefetchMaamar?.(maamarId);
    },
    [actions],
  );

  // Compute the maamar URL prefix/suffix once per mode/axis/query instead of 210 URLSearchParams builds
  const { hrefPrefix, hrefSuffix } = useMemo(() => {
    const marker = "__SM_ID__";
    const tmpl =
      (actionsReady ? actions.buildMaamarUrl?.(marker) : undefined) ??
      `/maamar/${marker}`;
    const idx = tmpl.indexOf(marker);
    if (idx < 0) return { hrefPrefix: "/maamar/", hrefSuffix: "" };
    return {
      hrefPrefix: tmpl.slice(0, idx),
      hrefSuffix: tmpl.slice(idx + marker.length),
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [actions, actionsReady, studyMode, readingLens, tocAxis, tocQuery]);

  const renderEntryItem = (entry: TocEntry): ReactNode => (
    <TocMaamarLink
      key={entry.maamar_id}
      entry={entry}
      uiLang={uiLang}
      isActive={entry.maamar_id === currentMaamarId}
      href={`${hrefPrefix}${encodeURIComponent(entry.maamar_id)}${hrefSuffix}`}
      bookmarked={bookmarkedMaamarIds.has(entry.maamar_id)}
      learned={learnedMaamarIds.has(entry.maamar_id)}
      onLinkClick={handleMaamarLinkClick}
      onPrefetch={handlePrefetch}
    />
  );

  // Memoize filtered ToC axis groupings separately from active maamar & collapse state
  const parshaGroups = useMemo(() => {
    if (toc === null || tocAxis !== "parsha") return [];
    const out: {
      readonly secKey: string;
      readonly sectionId: string;
      readonly titleHe: string;
      readonly totalCount: number;
      readonly years: readonly {
        readonly yrKey: string;
        readonly yearHe: string;
        readonly historicalEra: string;
        readonly eraLabelHe: string;
        readonly matching: readonly TocEntry[];
      }[];
    }[] = [];
    for (const vol of toc.volumes) {
      for (const sec of vol.sections) {
        const yearGroups = sec.years
          .map((yr) => {
            const matching = yr.maamarim
              .map((m) => tocById[m.maamar_id] ?? m)
              .filter((m) => matchesTocQuery(m, q));
            return {
              yrKey: `yr:${sec.section_id}:${String(yr.year_numeric)}`,
              yearHe: formatHebrewYearDisplay(yr.year_he),
              historicalEra: yr.historical_era ?? "",
              eraLabelHe: yr.era_label_he ?? "",
              matching,
            };
          })
          .filter((g) => g.matching.length > 0);
        if (yearGroups.length === 0) continue;
        const totalCount = yearGroups.reduce((sum, g) => sum + g.matching.length, 0);
        out.push({
          secKey: `sec:${sec.section_id}`,
          sectionId: sec.section_id,
          titleHe: sec.title_he,
          totalCount,
          years: yearGroups,
        });
      }
    }
    return out;
  }, [toc, tocAxis, tocById, q]);

  const chronYearGroups = useMemo(() => {
    if (toc === null || tocAxis !== "year") return [];
    const out: {
      readonly secKey: string;
      readonly yearHe: string;
      readonly historicalEra: string;
      readonly eraLabelHe: string;
      readonly historicalNoteHe: string;
      readonly matching: readonly TocEntry[];
    }[] = [];
    for (const yr of toc.chronological_years ?? []) {
      const matching = yr.maamar_ids
        .map((id) => tocById[id])
        .filter((m): m is TocEntry => m !== undefined && matchesTocQuery(m, q));
      if (matching.length === 0) continue;
      out.push({
        secKey: `chron:${String(yr.year_numeric)}`,
        yearHe: formatHebrewYearDisplay(yr.year_he),
        historicalEra: yr.historical_era ?? "",
        eraLabelHe: yr.era_label_he ?? "",
        historicalNoteHe: yr.historical_note_he ?? "",
        matching,
      });
    }
    return out;
  }, [toc, tocAxis, tocById, q]);

  const occasionGroups = useMemo(() => {
    if (toc === null || tocAxis !== "occasions") return [];
    const occSources = toc.special_occasions_index ?? toc.occasion_buckets ?? [];
    const out: {
      readonly secKey: string;
      readonly bucketId: string;
      readonly labelHe: string;
      readonly descriptionHe: string;
      readonly matching: readonly TocEntry[];
    }[] = [];
    for (const bucket of occSources) {
      const matching = bucket.maamar_ids
        .map((id) => tocById[id])
        .filter((m): m is TocEntry => m !== undefined && matchesTocQuery(m, q));
      if (matching.length === 0) continue;
      out.push({
        secKey: `occ:${bucket.bucket_id}`,
        bucketId: bucket.bucket_id,
        labelHe: bucket.label_he,
        descriptionHe: bucket.description_he ?? "",
        matching,
      });
    }
    return out;
  }, [toc, tocAxis, tocById, q]);

  const matchingHeaders = useMemo(() => {
    if (toc === null || tocAxis !== "headers") return [];
    return flatTocList.filter((m) => matchesTocQuery(m, q));
  }, [toc, tocAxis, flatTocList, q]);

  const axisTabs: readonly { readonly id: TocAxis; readonly label: string }[] = [
    { id: "parsha", label: dict.axisParsha },
    { id: "year", label: dict.axisYear },
    { id: "occasions", label: dict.axisOccasions },
    { id: "headers", label: dict.axisHeaders },
  ];

  const renderTreeBody = (): ReactNode => {
    if (toc === null) return null;

    if (tocAxis === "parsha") {
      if (parshaGroups.length === 0) {
        return (
          <p
            dir={dir}
            style={{
              textAlign: "center",
              padding: "1.5rem",
              color: "var(--ink-muted)",
            }}
          >
            {dict.tocNoMatches}
          </p>
        );
      }

      const futureTitles = (toc.future_sections ?? [])
        .map((s) => s.title_he)
        .join(" · ");

      return (
        <>
          {parshaGroups.map((sec) => {
            const secCollapsed = !isSearchActive && !expandedTocGroups.has(sec.secKey);
            return (
              <section
                key={sec.secKey}
                className={`toc-section-block${secCollapsed ? " collapsed" : ""}`}
              >
                <button
                  type="button"
                  className="toc-section-header"
                  data-toc-collapse={sec.secKey}
                  aria-expanded={!secCollapsed}
                  dir={dir}
                  onClick={() => actions.toggleTocGroupCollapse?.(sec.secKey)}
                >
                  <span className="toc-header-main">
                    <CollapseChevron />
                    <span className="toc-header-title">
                      {sectionTitleUi(uiLang, sec.sectionId, sec.titleHe)}
                    </span>
                  </span>
                  <span className="toc-count-badge" dir={dir}>
                    {dict.tocCountMaamarim(sec.totalCount)}
                  </span>
                </button>
                <div className="toc-section-body" hidden={secCollapsed}>
                  {sec.years.map((yr) => {
                    const yrCollapsed =
                      !isSearchActive && !expandedTocGroups.has(yr.yrKey);
                    return (
                      <div
                        key={yr.yrKey}
                        className={`toc-year-group${yrCollapsed ? " collapsed" : ""}`}
                      >
                        <button
                          type="button"
                          className="toc-year-title toc-year-toggle"
                          data-toc-collapse={yr.yrKey}
                          aria-expanded={!yrCollapsed}
                          dir={dir}
                          onClick={() => actions.toggleTocGroupCollapse?.(yr.yrKey)}
                        >
                          <span className="toc-header-main">
                            <CollapseChevron />
                            <span className="toc-header-title">
                              {dict.tocYearPrefix(yr.yearHe)}
                            </span>
                          </span>
                          <span className="era-tag">
                            {eraLabelUi(uiLang, yr.historicalEra, yr.eraLabelHe)}
                          </span>
                        </button>
                        <div className="toc-year-body" hidden={yrCollapsed}>
                          {yr.matching.length > 0 ? (
                            yr.matching.map(renderEntryItem)
                          ) : (
                            <div
                              dir={dir}
                              style={{
                                padding: "0.65rem 0.85rem",
                                fontSize: "0.78rem",
                                color: "var(--ink-muted)",
                              }}
                            >
                              {dict.tocFutureParshiyos}
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            );
          })}
          {!isSearchActive && futureTitles !== "" && (
            <div
              dir={dir}
              style={{
                padding: "0.85rem",
                textAlign: "center",
                fontSize: "0.74rem",
                color: "var(--ink-faint)",
              }}
            >
              {dict.tocFutureParshiyos} {futureTitles}
            </div>
          )}
        </>
      );
    }

    if (tocAxis === "year") {
      if (chronYearGroups.length === 0) {
        return (
          <p
            dir={dir}
            style={{
              textAlign: "center",
              padding: "1.5rem",
              color: "var(--ink-muted)",
            }}
          >
            {dict.tocNoMatches}
          </p>
        );
      }
      return chronYearGroups.map((yr) => {
        const secCollapsed = !isSearchActive && !expandedTocGroups.has(yr.secKey);
        return (
          <section
            key={yr.secKey}
            className={`toc-section-block${secCollapsed ? " collapsed" : ""}`}
          >
            <button
              type="button"
              className="toc-section-header"
              data-toc-collapse={yr.secKey}
              aria-expanded={!secCollapsed}
              dir={dir}
              onClick={() => actions.toggleTocGroupCollapse?.(yr.secKey)}
            >
              <span className="toc-header-main">
                <CollapseChevron />
                <span className="toc-header-title">
                  {dict.tocYearPrefix(yr.yearHe)}
                </span>
              </span>
              <span className="toc-count-badge" dir={dir}>
                {dict.tocCountMaamarim(yr.matching.length)}
              </span>
            </button>
            <div className="toc-section-body" hidden={secCollapsed}>
              <div className="toc-year-title">
                <span className="era-tag">
                  {eraLabelUi(uiLang, yr.historicalEra, yr.eraLabelHe)}
                </span>
                {yr.historicalNoteHe !== "" && (
                  <span
                    className="era-tag"
                    dir="rtl"
                    style={{ fontWeight: 400 }}
                  >
                    {yr.historicalNoteHe}
                  </span>
                )}
              </div>
              {yr.matching.length > 0 ? (
                yr.matching.map(renderEntryItem)
              ) : (
                <div
                  dir={dir}
                  style={{
                    padding: "0.65rem 0.85rem",
                    fontSize: "0.78rem",
                    color: "var(--ink-muted)",
                  }}
                >
                  {dict.tocFutureParshiyos}
                </div>
              )}
            </div>
          </section>
        );
      });
    }

    if (tocAxis === "occasions") {
      if (occasionGroups.length === 0) {
        return (
          <p
            dir={dir}
            style={{
              textAlign: "center",
              padding: "1.5rem",
              color: "var(--ink-muted)",
            }}
          >
            {dict.tocNoMatches}
          </p>
        );
      }
      return occasionGroups.map((bucket) => {
        const secCollapsed = !isSearchActive && !expandedTocGroups.has(bucket.secKey);
        const enMeta = OCCASION_BUCKET_LABELS_EN[bucket.bucketId];
        const title =
          uiLang === "en" && enMeta !== undefined ? enMeta.label : bucket.labelHe;
        const desc =
          uiLang === "en" && enMeta !== undefined
            ? enMeta.desc
            : bucket.descriptionHe;

        return (
          <section
            key={bucket.secKey}
            className={`toc-section-block${secCollapsed ? " collapsed" : ""}`}
          >
            <button
              type="button"
              className="toc-section-header"
              data-toc-collapse={bucket.secKey}
              aria-expanded={!secCollapsed}
              dir={dir}
              onClick={() => actions.toggleTocGroupCollapse?.(bucket.secKey)}
            >
              <span className="toc-header-main">
                <CollapseChevron />
                <span className="toc-header-title">{title}</span>
              </span>
              <span className="toc-count-badge" dir={dir}>
                {dict.tocCountMaamarim(bucket.matching.length)}
              </span>
            </button>
            <div className="toc-section-body" hidden={secCollapsed}>
              {desc !== "" && (
                <div className="toc-year-title" dir={dir}>
                  <span className="era-tag" style={{ fontWeight: 400 }}>
                    {desc}
                  </span>
                </div>
              )}
              {bucket.matching.length > 0 ? (
                bucket.matching.map(renderEntryItem)
              ) : (
                <div
                  dir={dir}
                  style={{
                    padding: "0.65rem 0.85rem",
                    fontSize: "0.78rem",
                    color: "var(--ink-muted)",
                  }}
                >
                  {dict.tocFutureParshiyos}
                </div>
              )}
            </div>
          </section>
        );
      });
    }

    // `headers` axis
    if (matchingHeaders.length === 0) {
      return (
        <p
          dir={dir}
          style={{
            textAlign: "center",
            padding: "1.5rem",
            color: "var(--ink-muted)",
          }}
        >
          {dict.tocNoMatches}
        </p>
      );
    }

    const allKey = "all:headers";
    const allCollapsed = !isSearchActive && !expandedTocGroups.has(allKey);

    return (
      <section
        className={`toc-section-block${allCollapsed ? " collapsed" : ""}`}
      >
        <button
          type="button"
          className="toc-section-header"
          data-toc-collapse={allKey}
          aria-expanded={!allCollapsed}
          dir={dir}
          onClick={() => actions.toggleTocGroupCollapse?.(allKey)}
        >
          <span className="toc-header-main">
            <CollapseChevron />
            <span className="toc-header-title">{dict.tocAllHeaders}</span>
          </span>
          <span className="toc-count-badge" dir={dir}>
            {dict.tocCountMaamarim(matchingHeaders.length)}
          </span>
        </button>
        <div className="toc-section-body" hidden={allCollapsed}>
          {matchingHeaders.map(renderEntryItem)}
        </div>
      </section>
    );
  };

  return (
    <>
      <div className="toc-header" dir={dir}>
        <div className="toc-mobile-bar mobile-only" dir={dir}>
          <span className="toc-mobile-title" dir={dir}>
            {dict.mobileTocTitle}
          </span>
          <button
            type="button"
            id="btn-close-toc"
            className="icon-btn"
            aria-label={dict.closeAria}
            onClick={() => actions.closeMobileToc?.({ restoreFocus: true })}
          >
            <CloseIcon size={16} />
          </button>
        </div>

        <div className="toc-search-wrap">
          <input
            type="search"
            id="toc-search"
            className="toc-search-input"
            placeholder={dict.tocSearchPlaceholder}
            dir={dir}
            autoComplete="off"
            value={tocQuery}
            onChange={(e) => actions.setTocQuery?.(e.target.value, false)}
            onBlur={(e) => actions.setTocQuery?.(e.target.value, true)}
          />
        </div>

        <nav className="toc-axis-tabs" aria-label={dict.tocAxisAria} dir={dir}>
          {axisTabs.map((tab) => {
            const active = tocAxis === tab.id;
            return (
              <a
                key={tab.id}
                className={`axis-tab${active ? " active" : ""}`}
                data-axis={tab.id}
                href={actions.buildTocAxisUrl?.(tab.id) ?? `/?axis=${tab.id}`}
                aria-current={active ? "true" : undefined}
                onClick={(e) => {
                  if (
                    activeView !== "reader" &&
                    !e.ctrlKey &&
                    !e.metaKey &&
                    !e.shiftKey &&
                    !e.altKey &&
                    e.button === 0
                  ) {
                    e.preventDefault();
                    actions.setTocAxis?.(tab.id);
                  }
                }}
              >
                {tab.label}
              </a>
            );
          })}
        </nav>
      </div>

      <div id="toc-tree" className="toc-tree" ref={treeRef}>
        {lastRead !== null && lastReadEntry !== undefined && (
          <div className="continue-reading-banner" dir={dir}>
            <span>{dict.continueReadingLabel}</span>
            <a
              className="continue-reading-link"
              href={
                actions.buildMaamarUrl?.(lastReadEntry.maamar_id, {
                  seg: lastRead.segIndex,
                  sub: lastRead.subIndex ?? null,
                }) ?? `/maamar/${lastReadEntry.maamar_id}`
              }
              dir="rtl"
              onClick={handleMaamarLinkClick}
            >
              {lastReadEntry.header_he}
            </a>
          </div>
        )}
        {renderTreeBody()}
      </div>
    </>
  );
});
