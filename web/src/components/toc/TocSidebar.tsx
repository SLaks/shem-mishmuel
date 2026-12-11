import { useCallback, useLayoutEffect, useRef, type ReactNode } from "react";
import { matchesQuery } from "../../../search-matcher.js";
import { getBookmarks, isMaamarLearned } from "../../../study-store.js";
import {
  OCCASION_BUCKET_LABELS_EN,
  SECTION_LABELS_EN,
  eraLabelUi,
  formatOccasionUi,
  getUiDir,
  getUiStrings,
  sectionTitleUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type {
  TocAxis,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";

const MOBILE_BREAKPOINT = 980;

function matchesTocQuery(entry: TocEntry, q: string): boolean {
  if (q === "") return true;
  return matchesQuery(
    [
      entry.header_he,
      entry.dibur_hamatchil_he,
      entry.one_line_summary_he ?? "",
      entry.year_he ?? "",
      entry.year_numeric !== undefined ? String(entry.year_numeric) : "",
      entry.occasion_label_he,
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
}

function TocMaamarLink({
  entry,
  uiLang,
  isActive,
  href,
  bookmarked,
  learned,
  onLinkClick,
}: MaamarLinkProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  return (
    <a
      className={`toc-maamar-btn${isActive ? " active" : ""}`}
      data-mid={entry.maamar_id}
      href={href}
      aria-current={isActive ? "page" : undefined}
      onClick={onLinkClick}
    >
      <div className="toc-maamar-top">
        <span className="toc-occ-pill" dir={dir}>
          {formatOccasionUi(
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
                ✓
              </span>
            )}
            {bookmarked && (
              <span className="toc-bookmark-mark" title={dict.bookmarkBtn}>
                🔖
              </span>
            )}
          </span>
        )}
        <span className="toc-meta-mini" dir={dir}>
          {dict.tocItemMeta(
            entry.stats.estimated_minutes,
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
}

export function TocSidebar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const activeView = useAppSelector((s) => s.activeView);
  const toc = useAppSelector((s) => s.toc);
  const flatTocList = useAppSelector((s) => s.flatTocList);
  const tocById = useAppSelector((s) => s.tocById);
  const tocAxis = useAppSelector((s) => s.tocAxis);
  const tocQuery = useAppSelector((s) => s.tocQuery);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);
  const continueReading = useAppSelector((s) => s.continueReading);
  const collapsedTocGroups = useAppSelector((s) => s.collapsedTocGroups);
  const studyRevision = useAppSelector((s) => s.studyRevision);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const treeRef = useRef<HTMLDivElement | null>(null);

  const q = tocQuery.trim().toLowerCase();
  const isSearchActive = q !== "";

  // Derive bookmarked maamarim + continue reading on every study revision
  const bookmarkedMaamarIds = new Set<string>();
  if (studyRevision >= 0) {
    for (const bm of getBookmarks()) {
      bookmarkedMaamarIds.add(bm.maamarId);
    }
  }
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
    const h = firstHeader ? Math.round(firstHeader.getBoundingClientRect().height) : 42;
    container.style.setProperty("--toc-section-header-h", `${String(h > 0 ? h : 42)}px`);
  }, []);

  useLayoutEffect(() => {
    syncStickyOffsets();
    const container = treeRef.current;
    if (container === null || typeof ResizeObserver === "undefined") return;
    const obs = new ResizeObserver(() => {
      syncStickyOffsets();
    });
    obs.observe(container);
    return () => {
      obs.disconnect();
    };
  }, [syncStickyOffsets, toc, tocAxis, q, collapsedTocGroups, uiLang]);

  const handleMaamarLinkClick = useCallback((): void => {
    if (window.innerWidth <= MOBILE_BREAKPOINT) {
      actions.closeMobileToc?.();
    }
  }, [actions]);

  const buildItemHref = (maamarId: string): string =>
    actions.buildMaamarUrl?.(maamarId) ?? `/maamar/${maamarId}`;

  const renderEntryItem = (entry: TocEntry): ReactNode => (
    <TocMaamarLink
      key={entry.maamar_id}
      entry={entry}
      uiLang={uiLang}
      isActive={entry.maamar_id === currentMaamarId}
      href={buildItemHref(entry.maamar_id)}
      bookmarked={bookmarkedMaamarIds.has(entry.maamar_id)}
      learned={isMaamarLearned(entry.maamar_id)}
      onLinkClick={handleMaamarLinkClick}
    />
  );

  const axisTabs: readonly { readonly id: TocAxis; readonly label: string }[] = [
    { id: "parsha", label: dict.axisParsha },
    { id: "year", label: dict.axisYear },
    { id: "occasions", label: dict.axisOccasions },
    { id: "headers", label: dict.axisHeaders },
  ];

  const renderTreeBody = (): ReactNode => {
    if (toc === null) return null;

    if (tocAxis === "parsha") {
      const sectionNodes: ReactNode[] = [];
      for (const vol of toc.volumes) {
        for (const sec of vol.sections) {
          const yearGroups = sec.years
            .map((yr) => {
              const matching = yr.maamarim
                .map((m) => tocById[m.maamar_id] ?? m)
                .filter((m) => matchesTocQuery(m, q));
              return { yr, matching };
            })
            .filter((g) => g.matching.length > 0);

          if (yearGroups.length === 0) continue;

          const totalCount = yearGroups.reduce(
            (sum, g) => sum + g.matching.length,
            0,
          );
          const secKey = `sec:${sec.section_id}`;
          const secCollapsed = !isSearchActive && collapsedTocGroups.has(secKey);

          sectionNodes.push(
            <section
              key={secKey}
              className={`toc-section-block${secCollapsed ? " collapsed" : ""}`}
            >
              <button
                type="button"
                className="toc-section-header"
                data-toc-collapse={secKey}
                aria-expanded={!secCollapsed}
                dir={dir}
                onClick={() => actions.toggleTocGroupCollapse?.(secKey)}
              >
                <span className="toc-header-main">
                  <CollapseChevron />
                  <span className="toc-header-title">
                    {sectionTitleUi(uiLang, sec.section_id, sec.title_he)}
                  </span>
                </span>
                <span className="toc-count-badge" dir={dir}>
                  {dict.tocCountMaamarim(totalCount)}
                </span>
              </button>
              <div className="toc-section-body" hidden={secCollapsed}>
                {yearGroups.map(({ yr, matching }) => {
                  const yrKey = `yr:${sec.section_id}:${String(yr.year_numeric)}`;
                  const yrCollapsed =
                    !isSearchActive && collapsedTocGroups.has(yrKey);
                  return (
                    <div
                      key={yrKey}
                      className={`toc-year-group${yrCollapsed ? " collapsed" : ""}`}
                    >
                      <button
                        type="button"
                        className="toc-year-title toc-year-toggle"
                        data-toc-collapse={yrKey}
                        aria-expanded={!yrCollapsed}
                        dir={dir}
                        onClick={() => actions.toggleTocGroupCollapse?.(yrKey)}
                      >
                        <span className="toc-header-main">
                          <CollapseChevron />
                          <span className="toc-header-title">
                            {dict.tocYearPrefix(yr.year_he)}
                          </span>
                        </span>
                        <span className="era-tag">
                          {eraLabelUi(
                            uiLang,
                            yr.historical_era ?? "",
                            yr.era_label_he ?? "",
                          )}
                        </span>
                      </button>
                      <div className="toc-year-body" hidden={yrCollapsed}>
                        {matching.length > 0 ? (
                matching.map(renderEntryItem)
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
            </section>,
          );
        }
      }

      if (sectionNodes.length === 0) {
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
          {sectionNodes}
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
      const yearNodes: ReactNode[] = [];
      for (const yr of toc.chronological_years ?? []) {
        const matching = yr.maamar_ids
          .map((id) => tocById[id])
          .filter((m): m is TocEntry => m !== undefined && matchesTocQuery(m, q));
        if (matching.length === 0) continue;

        const secKey = `chron:${String(yr.year_numeric)}`;
        const secCollapsed = !isSearchActive && collapsedTocGroups.has(secKey);

        yearNodes.push(
          <section
            key={secKey}
            className={`toc-section-block${secCollapsed ? " collapsed" : ""}`}
          >
            <button
              type="button"
              className="toc-section-header"
              data-toc-collapse={secKey}
              aria-expanded={!secCollapsed}
              dir={dir}
              onClick={() => actions.toggleTocGroupCollapse?.(secKey)}
            >
              <span className="toc-header-main">
                <CollapseChevron />
                <span className="toc-header-title">
                  {dict.tocYearPrefix(yr.year_he)}
                </span>
              </span>
              <span className="toc-count-badge" dir={dir}>
                {dict.tocCountMaamarim(matching.length)}
              </span>
            </button>
            <div className="toc-section-body" hidden={secCollapsed}>
              <div className="toc-year-title">
                <span className="era-tag">
                  {eraLabelUi(
                    uiLang,
                    yr.historical_era ?? "",
                    yr.era_label_he ?? "",
                  )}
                </span>
                {yr.historical_note_he !== undefined &&
                  yr.historical_note_he !== "" && (
                    <span
                      className="era-tag"
                      dir="rtl"
                      style={{ fontWeight: 400 }}
                    >
                      {yr.historical_note_he}
                    </span>
                  )}
              </div>
              {matching.length > 0 ? (
                matching.map(renderEntryItem)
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
          </section>,
        );
      }
      if (yearNodes.length === 0) {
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
      return yearNodes;
    }

    if (tocAxis === "occasions") {
      const occSources =
        toc.special_occasions_index ?? toc.occasion_buckets ?? [];
      const occNodes: ReactNode[] = [];
      for (const bucket of occSources) {
        const matching = bucket.maamar_ids
          .map((id) => tocById[id])
          .filter((m): m is TocEntry => m !== undefined && matchesTocQuery(m, q));
        if (matching.length === 0 && isSearchActive) continue;

        const secKey = `occ:${bucket.bucket_id}`;
        const secCollapsed = !isSearchActive && collapsedTocGroups.has(secKey);
        const enMeta = OCCASION_BUCKET_LABELS_EN[bucket.bucket_id];
        const title =
          uiLang === "en" && enMeta !== undefined ? enMeta.label : bucket.label_he;
        const desc =
          uiLang === "en" && enMeta !== undefined
            ? enMeta.desc
            : bucket.description_he ?? "";

        occNodes.push(
          <section
            key={secKey}
            className={`toc-section-block${secCollapsed ? " collapsed" : ""}`}
          >
            <button
              type="button"
              className="toc-section-header"
              data-toc-collapse={secKey}
              aria-expanded={!secCollapsed}
              dir={dir}
              onClick={() => actions.toggleTocGroupCollapse?.(secKey)}
            >
              <span className="toc-header-main">
                <CollapseChevron />
                <span className="toc-header-title">{title}</span>
              </span>
              <span className="toc-count-badge" dir={dir}>
                {dict.tocCountMaamarim(matching.length)}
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
              {matching.length > 0 ? (
                matching.map(renderEntryItem)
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
          </section>,
        );
      }
      if (occNodes.length === 0) {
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
      return occNodes;
    }

    // `headers` axis
    const matchingAll = flatTocList.filter((m) => matchesTocQuery(m, q));
    if (matchingAll.length === 0) {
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
    const allCollapsed = !isSearchActive && collapsedTocGroups.has(allKey);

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
            {dict.tocCountMaamarim(matchingAll.length)}
          </span>
        </button>
        <div className="toc-section-body" hidden={allCollapsed}>
          {matchingAll.map(renderEntryItem)}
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
            ✕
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
}
