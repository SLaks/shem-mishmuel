import { useEffect, useRef, useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";
import type { CollapsibleSectionState } from "./topicsGroupingHelpers.ts";

export interface CategoryFilterOption {
  readonly id: string;
  readonly label: string;
  readonly count: number;
  readonly icon?: ReactNode;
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
  marginTop,
  headingTag = "h3",
  children,
}: CollapsibleTopicSectionProps): ReactNode {
  const HeadingEl = headingTag;
  const displayLabel = count !== undefined ? `${heading} (${String(count)})` : heading;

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
}

/**
 * Shared top filter bar for every `/topics` sub-view: category pills with live
 * item counts, active highlight, optional secondary filters, clear trigger, and
 * contextual Collapse All / Expand All control.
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
}: TopicsCategoryFilterBarProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const resolvedAllLabel = allLabel ?? dict.topicsFilterAll;
  const showReset = activeId !== null || hasExtraActiveFilter;

  if (
    options.length === 0 &&
    extraControls === undefined &&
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
