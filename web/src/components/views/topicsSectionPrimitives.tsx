import { useEffect, useRef, useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";
import type { CollapsibleSectionState, GroupByOption } from "./topicsGroupingHelpers.ts";
import type { TopicsDensityMode, TopicsSortMode } from "./topicsUrlState.ts";

export interface CategoryFilterOption {
  readonly id: string;
  readonly label: string;
  readonly count: number;
  readonly icon?: ReactNode;
}

export interface JumpSectionItem {
  readonly id: string;
  readonly label: string;
  readonly count: number;
}

export function TopicSectionChevron({ collapsed }: { readonly collapsed: boolean }): ReactNode {
  return (
    <svg
      className={`topics-section-chevron${collapsed ? " is-collapsed" : ""}`}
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

export interface CollapsibleTopicSectionProps {
  readonly id: string;
  readonly heading: string;
  readonly count?: number | undefined;
  readonly dir: "ltr" | "rtl";
  readonly collapsed: boolean;
  readonly onToggle: (id: string) => void;
  readonly hideHeader?: boolean | undefined;
  readonly marginTop?: string | undefined;
  readonly headingTag?: "h3" | "h4" | undefined;
  readonly children: ReactNode;
}

export function CollapsibleTopicSection({
  id,
  heading,
  count,
  dir,
  collapsed,
  onToggle,
  hideHeader = false,
  marginTop,
  headingTag = "h3",
  children,
}: CollapsibleTopicSectionProps): ReactNode {
  const HeadingEl = headingTag;
  const displayLabel = count !== undefined ? `${heading} (${String(count)})` : heading;

  if (hideHeader) {
    return (
      <section
        className="topics-collapsible-section is-header-hidden"
        data-topics-section={id}
        style={marginTop !== undefined ? { marginTop } : undefined}
      >
        <div className="topics-section-body">{children}</div>
      </section>
    );
  }

  return (
    <section
      className={`topics-collapsible-section${collapsed ? " is-collapsed" : ""}`}
      data-topics-section={id}
      style={marginTop !== undefined ? { marginTop } : undefined}
    >
      <HeadingEl className="graph-section-heading topics-section-heading-wrap" dir={dir}>
        <button
          type="button"
          className="topics-section-toggle"
          aria-expanded={!collapsed}
          data-topics-section-toggle={id}
          dir={dir}
          onClick={() => {
            onToggle(id);
          }}
        >
          <TopicSectionChevron collapsed={collapsed} />
          <span className="topics-section-toggle-label">{displayLabel}</span>
        </button>
      </HeadingEl>
      <div className="topics-section-body" hidden={collapsed}>
        {collapsed ? null : children}
      </div>
    </section>
  );
}

export interface TopicsCategoryFilterBarProps {
  readonly uiLang: UiLang;
  readonly ariaLabel: string;
  readonly allLabel?: string | undefined;
  readonly totalCount: number;
  readonly options: readonly CategoryFilterOption[];
  readonly activeId: string | null;
  readonly onSelect: (id: string | null) => void;
  readonly collapseState?: CollapsibleSectionState | undefined;
  readonly extraControls?: ReactNode;
  readonly dataTestId?: string | undefined;
  readonly onClearAll?: (() => void) | undefined;
  readonly hasExtraActiveFilter?: boolean | undefined;
  readonly groupOptions?: readonly GroupByOption[] | undefined;
  readonly activeGroupId?: string | undefined;
  readonly onSelectGroup?: ((id: string) => void) | undefined;
  readonly sortOptions?: readonly { readonly id: TopicsSortMode; readonly label: string }[] | undefined;
  readonly activeSort?: TopicsSortMode | undefined;
  readonly onSelectSort?: ((mode: TopicsSortMode) => void) | undefined;
  readonly density?: TopicsDensityMode | undefined;
  readonly onSelectDensity?: ((mode: TopicsDensityMode) => void) | undefined;
  readonly jumpSections?: readonly JumpSectionItem[] | undefined;
}

/**
 * Shared filter bar for every `/topics` sub-view (normal document flow so it
 * scrolls away naturally with the page and never overlaps content or floats
 * detached when the main header hides):
 *  - Optional segmented `Group by` switcher
 *  - Category pills with live counts
 *  - Optional `Sort` dropdown + `Detailed / Compact` density toggle
 *  - Clear trigger + contextual `Collapse All / Expand All`
 *  - Optional Jump-to-Category chip rail for multi-section views
 */
export function TopicsCategoryFilterBar({
  uiLang,
  ariaLabel,
  allLabel,
  totalCount,
  options,
  activeId,
  onSelect,
  collapseState,
  extraControls,
  dataTestId,
  onClearAll,
  hasExtraActiveFilter = false,
  groupOptions,
  activeGroupId,
  onSelectGroup,
  sortOptions,
  activeSort = "default",
  onSelectSort,
  density,
  onSelectDensity,
  jumpSections,
}: TopicsCategoryFilterBarProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const resolvedAllLabel = allLabel ?? dict.topicsFilterAll;
  const showReset = activeId !== null || hasExtraActiveFilter;
  const hasToolbarRow =
    (groupOptions !== undefined && groupOptions.length > 1 && onSelectGroup !== undefined) ||
    (sortOptions !== undefined && sortOptions.length > 1 && onSelectSort !== undefined) ||
    (density !== undefined && onSelectDensity !== undefined);
  const jumpDuplicatesFilterPills =
    jumpSections !== undefined &&
    options.length > 0 &&
    jumpSections.length === options.length &&
    jumpSections.every((sec, idx) => options[idx]?.label === sec.label);
  const showJumpRail =
    jumpSections !== undefined &&
    jumpSections.length >= 3 &&
    activeId === null &&
    !jumpDuplicatesFilterPills;

  if (
    options.length === 0 &&
    extraControls === undefined &&
    !hasToolbarRow &&
    collapseState?.showCollapseAll !== true
  ) {
    return null;
  }

  return (
    <div
      className="topics-filter-bar"
      dir={dir}
      data-topics-filter-bar={dataTestId ?? "1"}
    >
      {hasToolbarRow && (
        <div className="topics-filter-controls-row" dir={dir}>
          {groupOptions !== undefined && groupOptions.length > 1 && onSelectGroup !== undefined && (
            <div className="topics-groupby-wrap" role="group" aria-label={dict.topicsGroupByLabel} dir={dir}>
              <span className="topics-control-label">{dict.topicsGroupByLabel}</span>
              <div className="topics-segmented-group" dir={dir}>
                {groupOptions.map((gOpt) => {
                  const isAct = activeGroupId === gOpt.id;
                  return (
                    <button
                      key={gOpt.id}
                      type="button"
                      className={`topics-segmented-btn${isAct ? " active" : ""}`}
                      aria-pressed={isAct}
                      data-topics-groupby={gOpt.id}
                      onClick={() => {
                        onSelectGroup(gOpt.id);
                      }}
                    >
                      {gOpt.label}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="topics-right-controls" dir={dir}>
            {sortOptions !== undefined && sortOptions.length > 1 && onSelectSort !== undefined && (
              <label className="topics-sort-wrap" dir={dir}>
                <span className="topics-control-label">{dict.topicsSortLabel}</span>
                <select
                  className="topics-sort-select"
                  data-topics-sort="1"
                  value={activeSort}
                  dir={dir}
                  onChange={(e) => {
                    onSelectSort(e.target.value as TopicsSortMode);
                  }}
                >
                  {sortOptions.map((sOpt) => (
                    <option key={sOpt.id} value={sOpt.id}>
                      {sOpt.label}
                    </option>
                  ))}
                </select>
              </label>
            )}

            {density !== undefined && onSelectDensity !== undefined && (
              <div className="topics-segmented-group" role="group" aria-label={dict.topicsDensityLabel} dir={dir}>
                <button
                  type="button"
                  className={`topics-segmented-btn${density === "detailed" ? " active" : ""}`}
                  aria-pressed={density === "detailed"}
                  data-topics-density="detailed"
                  onClick={() => {
                    onSelectDensity("detailed");
                  }}
                >
                  {dict.topicsDensityDetailed}
                </button>
                <button
                  type="button"
                  className={`topics-segmented-btn${density === "compact" ? " active" : ""}`}
                  aria-pressed={density === "compact"}
                  data-topics-density="compact"
                  onClick={() => {
                    onSelectDensity("compact");
                  }}
                >
                  {dict.topicsDensityCompact}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      <div className="topics-filter-main-row" dir={dir}>
        <div className="topics-filter-pills" role="group" aria-label={ariaLabel} dir={dir}>
          {options.length > 0 && (
            <button
              type="button"
              className={`pill-filter topics-filter-pill${activeId === null ? " active" : ""}`}
              aria-pressed={activeId === null}
              data-topics-filter-pill="all"
              dir={dir}
              onClick={() => {
                onSelect(null);
              }}
            >
              <span>{resolvedAllLabel}</span>
              <span className="topics-pill-count" dir="ltr">
                {String(totalCount)}
              </span>
            </button>
          )}
          {options.map((opt) => {
            const isActive = activeId === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                className={`pill-filter topics-filter-pill${isActive ? " active" : ""}`}
                aria-pressed={isActive}
                data-topics-filter-pill={opt.id}
                dir={dir}
                onClick={() => {
                  onSelect(isActive ? null : opt.id);
                }}
              >
                {opt.icon !== undefined && opt.icon}
                <span>{opt.label}</span>
                <span className="topics-pill-count" dir="ltr">
                  {String(opt.count)}
                </span>
              </button>
            );
          })}
          {extraControls}
        </div>

        {(showReset || collapseState?.showCollapseAll === true) && (
          <div className="topics-filter-actions" dir={dir}>
            {showReset && (
              <button
                type="button"
                className="subtle-btn topics-clear-filter-btn"
                data-topics-clear-filters="1"
                dir={dir}
                onClick={() => {
                  onSelect(null);
                  onClearAll?.();
                }}
              >
                {dict.topicsClearFiltersBtn}
              </button>
            )}
            {collapseState?.showCollapseAll === true && (
              <button
                type="button"
                className="subtle-btn topics-collapse-all-btn"
                data-topics-collapse-all="1"
                aria-pressed={collapseState.areAllCollapsed}
                dir={dir}
                onClick={collapseState.toggleCollapseAll}
              >
                {collapseState.areAllCollapsed
                  ? dict.topicsExpandAllBtn
                  : dict.topicsCollapseAllBtn}
              </button>
            )}
          </div>
        )}
      </div>

      {showJumpRail && (
        <nav className="topics-jump-rail" aria-label={dict.topicsJumpToAria} dir={dir}>
          {jumpSections.slice(0, 12).map((sec) => (
            <button
              key={sec.id}
              type="button"
              className="topics-jump-chip"
              data-topics-jump={sec.id}
              dir={dir}
              onClick={() => {
                collapseState?.expandSection(sec.id);
                const escaped =
                  typeof CSS !== "undefined" && typeof CSS.escape === "function"
                    ? CSS.escape(sec.id)
                    : sec.id.replace(/["\\]/g, "\\$&");
                const el = document.querySelector<HTMLElement>(
                  `[data-topics-section="${escaped}"]`,
                );
                el?.scrollIntoView({ behavior: "smooth", block: "start" });
              }}
            >
              <span>{sec.label}</span>
              <span className="topics-pill-count" dir="ltr">
                {String(sec.count)}
              </span>
            </button>
          ))}
        </nav>
      )}
    </div>
  );
}

export interface ProgressiveBatchProps<T> {
  readonly items: readonly T[];
  readonly uiLang: UiLang;
  readonly initialCount?: number | undefined;
  readonly stepCount?: number | undefined;
  readonly renderItem: (item: T) => ReactNode;
}

export function ProgressiveBatchList<T>({
  items,
  uiLang,
  initialCount = 80,
  stepCount = 100,
  renderItem,
}: ProgressiveBatchProps<T>): ReactNode {
  const [visibleCount, setVisibleCount] = useState(initialCount);
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const hasMore = visibleCount < items.length;
  const dir = getUiDir(uiLang);

  useEffect(() => {
    if (!hasMore || typeof IntersectionObserver !== "function") return;
    const el = sentinelRef.current;
    if (el === null) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisibleCount((prev) => Math.min(items.length, prev + stepCount));
        }
      },
      { rootMargin: "800px" },
    );
    obs.observe(el);
    return () => {
      obs.disconnect();
    };
  }, [hasMore, items.length, stepCount]);

  const visibleItems = items.slice(0, visibleCount);

  return (
    <>
      {visibleItems.map(renderItem)}
      {hasMore && (
        <div
          ref={sentinelRef}
          dir={dir}
          style={{ textAlign: "center", padding: "0.75rem 0" }}
        >
          <button
            type="button"
            className="subtle-btn"
            onClick={() => {
              setVisibleCount((prev) => Math.min(items.length, prev + stepCount));
            }}
          >
            {uiLang === "en"
              ? `Show more (${String(items.length - visibleCount)} remaining)`
              : `הצג עוד (${String(items.length - visibleCount)} נוספים)`}
          </button>
        </div>
      )}
    </>
  );
}
