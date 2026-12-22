import { memo, useCallback, useId, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import {
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { TocEntry, UiLang } from "../../types/corpus.ts";
import {
  dominantValue,
  shouldHideSingleMatchedHeader,
  sortItemsByMode,
  useCollapsibleCategories,
  type GroupByOption,
} from "./topicsGroupingHelpers.ts";
import {
  CollapsibleTopicSection,
  TopicsCategoryFilterBar,
  type CategoryFilterOption,
} from "./topicsSectionPrimitives.tsx";
import { useTopicsViewParams, type TopicsSortMode } from "./topicsUrlState.ts";

export type CrossYearEraBandId =
  | "pre_wwi_sochatchov"
  | "wwi_refugee_lodz"
  | "post_wwi_poland_otwock";

export interface CrossYearRowView {
  readonly maamarId: string;
  readonly headerHe: string;
  readonly sectionId: string;
  readonly sectionTitleHe: string;
  readonly yearNum: number;
  readonly yearHe: string;
  readonly eraBand: CrossYearEraBandId;
  readonly openingCatalystHe: string;
  readonly kushyaHe: string;
  readonly coreYesodHe: string;
  readonly avodahHe: string;
  readonly sharedAnchorsHe: readonly string[];
  readonly uniqueAnchorsHe: readonly string[];
}

export interface CrossYearEdgeView {
  readonly id: string;
  readonly fromMaamarId: string;
  readonly toMaamarId: string;
  readonly kind: "self_ref" | "cross_year_evolution" | "calendar_bridge";
  readonly relationLabelHe?: string;
  readonly verified: boolean;
}

export interface CrossYearGroupView {
  readonly groupId: string;
  readonly titleHe: string;
  readonly basis?: string;
  readonly anchorRef?: string;
  readonly isCalendarBridge: boolean;
  readonly sectionsInvolved: readonly string[];
  readonly yearSpanLabelHe: string;
  readonly distinctYearCount?: number;
  readonly rows: readonly CrossYearRowView[];
  readonly edges: readonly CrossYearEdgeView[];
}

export interface CrossYearMatrixViewProps {
  readonly uiLang: UiLang;
  readonly groups: readonly CrossYearGroupView[];
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly isLoading?: boolean;
  readonly initialGroupId?: string | null;
  readonly q?: string;
}

const RIVER_MIN_YEAR = 5670;
const RIVER_MAX_YEAR = 5686;
const RIVER_SVG_W = 248;
const RIVER_SPINE_X = 124;
const RIVER_BAND_GAP = 8;
const RIVER_BAND_HEADER_H = 22;
const RIVER_BAND_PAD_TOP = 10;
const RIVER_BAND_PAD_BOTTOM = 12;

interface VerticalBandLayout {
  readonly id: CrossYearEraBandId;
  readonly yearStart: number;
  readonly yearEnd: number;
  readonly top: number;
  readonly bottom: number;
  readonly nodeTop: number;
  readonly nodeBottom: number;
}

function buildVerticalBands(svgH: number): readonly VerticalBandLayout[] {
  const outerPad = 10;
  const specs: readonly {
    readonly id: CrossYearEraBandId;
    readonly yearStart: number;
    readonly yearEnd: number;
  }[] = [
    { id: "pre_wwi_sochatchov", yearStart: 5670, yearEnd: 5674 },
    { id: "wwi_refugee_lodz", yearStart: 5675, yearEnd: 5678 },
    { id: "post_wwi_poland_otwock", yearStart: 5679, yearEnd: 5686 },
  ];
  const fixedH =
    outerPad * 2 +
    RIVER_BAND_GAP * (specs.length - 1) +
    specs.length * (RIVER_BAND_HEADER_H + RIVER_BAND_PAD_TOP + RIVER_BAND_PAD_BOTTOM);
  const yearSpanTotal = RIVER_MAX_YEAR - RIVER_MIN_YEAR + 1;
  const variableH = Math.max(specs.length * 40, svgH - fixedH);

  let cursorY = outerPad;
  return specs.map((spec) => {
    const yearsCount = spec.yearEnd - spec.yearStart + 1;
    const innerH = Math.round((yearsCount / yearSpanTotal) * variableH);
    const top = cursorY;
    const nodeTop = top + RIVER_BAND_HEADER_H + RIVER_BAND_PAD_TOP;
    const nodeBottom = nodeTop + innerH;
    const bottom = nodeBottom + RIVER_BAND_PAD_BOTTOM;
    cursorY = bottom + RIVER_BAND_GAP;
    return {
      id: spec.id,
      yearStart: spec.yearStart,
      yearEnd: spec.yearEnd,
      top,
      bottom,
      nodeTop,
      nodeBottom,
    };
  });
}

/**
 * Map a Hebrew year (`5670..5686`) into its era band's dedicated node region,
 * keeping clear vertical space below every era label header.
 */
function yearToVerticalY(yearNum: number, bands: readonly VerticalBandLayout[]): number {
  const clamped = Math.max(RIVER_MIN_YEAR, Math.min(RIVER_MAX_YEAR, yearNum));
  const band =
    bands.find((b) => clamped >= b.yearStart && clamped <= b.yearEnd) ??
    bands[bands.length - 1];
  if (band === undefined) return 40;
  const span = Math.max(1, band.yearEnd - band.yearStart);
  const t = band.yearEnd === band.yearStart ? 0.5 : (clamped - band.yearStart) / span;
  return Math.round(band.nodeTop + t * (band.nodeBottom - band.nodeTop));
}

function bandLabel(band: CrossYearEraBandId, uiLang: UiLang): string {
  const dict = getUiStrings(uiLang);
  if (band === "pre_wwi_sochatchov") return dict.riverEraSochatchov;
  if (band === "wwi_refugee_lodz") return dict.riverEraLodz;
  return dict.riverEraOtwock;
}

/**
 * Shorten the end of a quadratic curve slightly so the SVG marker arrowhead
 * sits cleanly at the outer rim of the target node circle instead of inside it.
 */
function shortenQuadEnd(
  x0: number,
  y0: number,
  cx: number,
  cy: number,
  x1: number,
  y1: number,
  trimPx: number,
): { readonly ex: number; readonly ey: number } {
  const dx = x1 - cx;
  const dy = y1 - cy;
  const len = Math.hypot(dx, dy);
  if (len < 1) {
    const fdx = x1 - x0;
    const fdy = y1 - y0;
    const flen = Math.hypot(fdx, fdy);
    if (flen < 1) return { ex: x1, ey: y1 };
    const ratio = Math.min(trimPx, flen * 0.4) / flen;
    return { ex: x1 - fdx * ratio, ey: y1 - fdy * ratio };
  }
  const dist = Math.min(trimPx, len * 0.6);
  return {
    ex: Math.round((x1 - (dx / len) * dist) * 10) / 10,
    ey: Math.round((y1 - (dy / len) * dist) * 10) / 10,
  };
}

const RIVER_GROUP_IDS: readonly string[] = [
  "basis",
  "parsha",
  "era_coverage",
  "year_count",
];

function classifyEraCoverage(grp: CrossYearGroupView): string {
  const eras = new Set(grp.rows.map((r) => r.eraBand));
  if (eras.size >= 3) return "all_three";
  if (eras.size === 2) return "two";
  return "one";
}

function resolveDistinctYearCount(grp: CrossYearGroupView): number {
  if (grp.distinctYearCount !== undefined && grp.distinctYearCount >= 1) {
    return grp.distinctYearCount;
  }
  return Math.max(1, new Set(grp.rows.map((r) => r.yearNum)).size);
}

function classifyYearCount(grp: CrossYearGroupView): string {
  const n = resolveDistinctYearCount(grp);
  if (n >= 4) return "four_plus";
  if (n === 3) return "three";
  return "two";
}

const RIVER_BASIS_ORDER: readonly string[] = [
  "calendar_bridge",
  "kushya_target",
  "opening_anchor",
];

function resolveGroupBasis(grp: CrossYearGroupView): string {
  if (grp.basis !== undefined && RIVER_BASIS_ORDER.includes(grp.basis)) {
    return grp.basis;
  }
  return grp.isCalendarBridge ? "calendar_bridge" : "opening_anchor";
}

function isPlainLeftClick(e: MouseEvent<HTMLElement>): boolean {
  return e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey;
}

export const CrossYearMatrixView = memo(function CrossYearMatrixView({
  uiLang,
  groups,
  tocById,
  isLoading = false,
  initialGroupId = null,
  q = "",
}: CrossYearMatrixViewProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();
  const markerBaseId = useId();

  const [showFullDetails, setShowFullDetails] = useState(false);
  const params = useTopicsViewParams("basis", RIVER_GROUP_IDS);
  const [expandedBasisLists, setExpandedBasisLists] = useState<ReadonlySet<string>>(
    () => new Set(),
  );
  const [selectedGroupId, setSelectedGroupId] = useState<string | null>(initialGroupId);
  const [mobileYearKey, setMobileYearKey] = useState<string>("");
  const [hoveredMaamarId, setHoveredMaamarId] = useState<string | null>(null);
  const [selectedMaamarId, setSelectedMaamarId] = useState<string | null>(null);
  const viewRef = useRef<HTMLElement | null>(null);

  const activeHighlightId = hoveredMaamarId ?? selectedMaamarId;

  const scrollToMaamarBox = useCallback((maamarId: string, block: ScrollLogicalPosition): void => {
    const root = viewRef.current;
    if (root === null) return;
    const escaped = typeof CSS !== "undefined" && typeof CSS.escape === "function"
      ? CSS.escape(maamarId)
      : maamarId.replace(/["\\]/g, "\\$&");
    const cardEl = root.querySelector<HTMLElement>(`.river-stop-card[data-river-maamar="${escaped}"]`);
    if (cardEl !== null) {
      cardEl.scrollIntoView({ behavior: "smooth", block, inline: "center" });
    }
    const matrixCol = root.querySelector<HTMLElement>(`.matrix-desktop-scroll [data-matrix-col="${escaped}"]`);
    if (matrixCol !== null && block === "center") {
      matrixCol.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    }
  }, []);

  const queryFilteredGroups = useMemo(() => {
    const qClean = q.trim().toLowerCase();
    return groups.filter((g) => {
      if (qClean === "") return true;
      const hay = [
        g.groupId,
        g.titleHe,
        g.anchorRef ?? "",
        ...g.rows.flatMap((r) => [
          r.headerHe,
          r.yearHe,
          String(r.yearNum),
          r.openingCatalystHe,
          r.kushyaHe,
          r.coreYesodHe,
          r.avodahHe,
        ]),
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(qClean);
    });
  }, [groups, q]);

  const groupKeyFor = useCallback(
    (g: CrossYearGroupView): string => {
      if (params.groupBy === "parsha") {
        return dominantValue(g.sectionsInvolved, "other");
      }
      if (params.groupBy === "era_coverage") return classifyEraCoverage(g);
      if (params.groupBy === "year_count") return classifyYearCount(g);
      return resolveGroupBasis(g);
    },
    [params.groupBy],
  );

  const groupLabelFor = useCallback(
    (gid: string): string => {
      if (params.groupBy === "parsha") return sectionTitleUi(uiLang, gid, "");
      if (params.groupBy === "era_coverage") return dict.topicsEraCoverageLabels[gid] ?? gid;
      if (params.groupBy === "year_count") return dict.topicsYearCountLabels[gid] ?? gid;
      return dict.riverBasisLabels[gid] ?? gid;
    },
    [dict.riverBasisLabels, dict.topicsEraCoverageLabels, dict.topicsYearCountLabels, params.groupBy, uiLang],
  );

  const groupOrder = useMemo<readonly string[]>(() => {
    if (params.groupBy === "era_coverage") return ["all_three", "two", "one"];
    if (params.groupBy === "year_count") return ["four_plus", "three", "two"];
    if (params.groupBy === "parsha") {
      const counts = new Map<string, number>();
      for (const g of queryFilteredGroups) {
        const k = groupKeyFor(g);
        counts.set(k, (counts.get(k) ?? 0) + 1);
      }
      return Array.from(counts.entries())
        .sort((a, b) => b[1] - a[1])
        .map(([k]) => k);
    }
    return RIVER_BASIS_ORDER;
  }, [groupKeyFor, params.groupBy, queryFilteredGroups]);

  const basisFilterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const g of queryFilteredGroups) {
      const b = groupKeyFor(g);
      counts.set(b, (counts.get(b) ?? 0) + 1);
    }
    return groupOrder
      .map((b) => ({
        id: b,
        label: groupLabelFor(b),
        count: counts.get(b) ?? 0,
      }))
      .filter((opt) => opt.count > 0 || params.activeCat === opt.id);
  }, [groupKeyFor, groupLabelFor, groupOrder, params.activeCat, queryFilteredGroups]);

  const filteredGroups = useMemo(
    () =>
      params.activeCat === null
        ? queryFilteredGroups
        : queryFilteredGroups.filter((g) => groupKeyFor(g) === params.activeCat),
    [groupKeyFor, params.activeCat, queryFilteredGroups],
  );

  const groupedByBasis = useMemo(() => {
    const map = new Map<string, CrossYearGroupView[]>();
    for (const g of filteredGroups) {
      const b = groupKeyFor(g);
      const list = map.get(b) ?? [];
      list.push(g);
      map.set(b, list);
    }
    return groupOrder
      .map((b) => ({
        basis: b,
        label: groupLabelFor(b),
        items: sortItemsByMode(map.get(b) ?? [], params.sortBy, {
          getCount: (g) => resolveDistinctYearCount(g),
          getLabel: (g) => g.titleHe,
          getYear: (g) => g.rows[0]?.yearNum ?? 9999,
        }),
      }))
      .filter((grp) => grp.items.length > 0);
  }, [filteredGroups, groupKeyFor, groupLabelFor, groupOrder, params.sortBy]);

  const basisSectionIds = useMemo(
    () => groupedByBasis.map((g) => `river-${params.groupBy}-${g.basis}`),
    [groupedByBasis, params.groupBy],
  );
  const collapseState = useCollapsibleCategories(basisSectionIds, `river-${params.groupBy}`);

  const groupOptions = useMemo<readonly GroupByOption[]>(
    () => [
      { id: "basis", label: dict.topicsGroupLabels["basis"] ?? "Relation Type" },
      { id: "parsha", label: dict.topicsGroupLabels["parsha"] ?? "Parsha" },
      { id: "era_coverage", label: dict.topicsGroupLabels["era_coverage"] ?? "Era Span" },
      { id: "year_count", label: dict.topicsGroupLabels["year_count"] ?? "Years" },
    ],
    [dict.topicsGroupLabels],
  );

  const sortOptions = useMemo<readonly { readonly id: TopicsSortMode; readonly label: string }[]>(
    () => [
      { id: "default", label: dict.topicsSortDefault },
      { id: "count", label: dict.topicsSortCount },
      { id: "alpha", label: dict.topicsSortAlpha },
      { id: "chrono", label: dict.topicsSortChrono },
    ],
    [dict.topicsSortAlpha, dict.topicsSortChrono, dict.topicsSortCount, dict.topicsSortDefault],
  );

  const activeFilterLabel =
    params.activeCat !== null
      ? basisFilterOptions.find((o) => o.id === params.activeCat)?.label ?? null
      : null;

  const activeGroup = useMemo<CrossYearGroupView | null>(() => {
    if (filteredGroups.length === 0) return null;
    if (selectedGroupId !== null) {
      const hit = filteredGroups.find((g) => g.groupId === selectedGroupId);
      if (hit !== undefined) return hit;
    }
    if (initialGroupId !== null) {
      const initHit = filteredGroups.find(
        (g) => g.groupId.toLowerCase() === initialGroupId.toLowerCase(),
      );
      if (initHit !== undefined) return initHit;
    }
    return filteredGroups[0] ?? null;
  }, [filteredGroups, initialGroupId, selectedGroupId]);

  const sortedRows = useMemo<readonly CrossYearRowView[]>(() => {
    if (activeGroup === null) return [];
    return [...activeGroup.rows].sort((a, b) => a.yearNum - b.yearNum);
  }, [activeGroup]);

  const riverSvgH = useMemo(
    () => Math.max(460, Math.min(720, 340 + sortedRows.length * 46)),
    [sortedRows.length],
  );

  const verticalBands = useMemo(() => buildVerticalBands(riverSvgH), [riverSvgH]);

  const effectiveSvgH = useMemo(() => {
    const last = verticalBands[verticalBands.length - 1];
    return last !== undefined ? last.bottom + 10 : riverSvgH;
  }, [riverSvgH, verticalBands]);

  const { riverPoints, riverYearHeaders } = useMemo(() => {
    const byYear = new Map<number, CrossYearRowView[]>();
    for (const row of sortedRows) {
      const list = byYear.get(row.yearNum) ?? [];
      list.push(row);
      byYear.set(row.yearNum, list);
    }
    const map = new Map<
      string,
      { readonly x: number; readonly y: number; readonly row: CrossYearRowView }
    >();
    const headers: {
      readonly yearNum: number;
      readonly yearHe: string;
      readonly y: number;
      readonly labelX: number;
      readonly count: number;
    }[] = [];
    for (const [yearNum, rowsInYear] of byYear.entries()) {
      const y = yearToVerticalY(yearNum, verticalBands);
      const count = rowsInYear.length;
      const step = count <= 1 ? 0 : Math.min(18, 60 / (count - 1));
      const startX = RIVER_SPINE_X - ((count - 1) * step) / 2;
      for (let i = 0; i < rowsInYear.length; i += 1) {
        const row = rowsInYear[i];
        if (row === undefined) continue;
        const x = Math.max(94, Math.min(156, startX + i * step));
        map.set(row.maamarId, { x, y, row });
      }
      const firstRow = rowsInYear[0];
      if (firstRow !== undefined) {
        headers.push({
          yearNum,
          yearHe: firstRow.yearHe,
          y,
          // Dedicated left label lane — never crosses the spine or node dots
          labelX: 80,
          count,
        });
      }
    }
    return { riverPoints: map, riverYearHeaders: headers };
  }, [sortedRows, verticalBands]);

  const activeMobileRow = useMemo<CrossYearRowView | null>(() => {
    if (sortedRows.length === 0) return null;
    if (mobileYearKey !== "") {
      const found = sortedRows.find((r) => r.maamarId === mobileYearKey);
      if (found !== undefined) return found;
    }
    return sortedRows[0] ?? null;
  }, [mobileYearKey, sortedRows]);

  const launchRiverTrail = useCallback(
    (e: MouseEvent<HTMLAnchorElement>, startIdx: number): void => {
      if (!isPlainLeftClick(e) || activeGroup === null || sortedRows.length === 0) return;
      if (actions.startGraphTrail === undefined) return;
      e.preventDefault();
      actions.startGraphTrail({
        titleHe: activeGroup.titleHe,
        stops: sortedRows.map((r) => ({
          maamarId: r.maamarId,
          segIndex: null,
          labelHe: `${yearDisplayUi(uiLang, r.yearHe, r.yearNum)} · ${r.headerHe}`,
        })),
        currentIndex: Math.max(0, Math.min(sortedRows.length - 1, startIdx)),
      });
    },
    [actions, activeGroup, sortedRows, uiLang],
  );

  if (isLoading) {
    return (
      <div className="loading-state" dir={dir}>
        {dict.riverLoadingHint}
      </div>
    );
  }

  const sochBand = verticalBands[0];
  const lodzBand = verticalBands[1];
  const otwBand = verticalBands[2];

  const renderMaamarHref = (maamarId: string): string =>
    actions.buildMaamarUrl?.(maamarId) ?? `/maamar/${encodeURIComponent(maamarId)}`;

  return (
    <section
      ref={viewRef}
      className="cross-year-matrix-view"
      data-cross-year-view="1"
      aria-label={dict.riverHeading}
      dir={dir}
    >
      <div className="cross-year-head" dir={dir}>
        <div className="cross-year-title-wrap">
          <p className="cross-year-subtitle" dir={dir}>
            {dict.riverSubtitle}
          </p>
        </div>
      </div>

      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={dict.riverFilterGroupsAria}
        totalCount={queryFilteredGroups.length}
        options={basisFilterOptions}
        activeId={params.activeCat}
        onSelect={(id) => {
          params.setActiveCat(id);
          if (id !== null) collapseState.expandSection(`river-${params.groupBy}-${id}`);
        }}
        collapseState={collapseState}
        groupOptions={groupOptions}
        activeGroupId={params.groupBy}
        onSelectGroup={params.setGroupBy}
        sortOptions={sortOptions}
        activeSort={params.sortBy}
        onSelectSort={params.setSortBy}
        jumpSections={groupedByBasis.map((g) => ({
          id: `river-${params.groupBy}-${g.basis}`,
          label: g.label,
          count: g.items.length,
        }))}
        dataTestId="river"
        extraControls={
          <button
            type="button"
            className={`pill-filter${showFullDetails ? " active" : ""}`}
            aria-pressed={showFullDetails}
            data-toggle-full-details="1"
            onClick={() => {
              setShowFullDetails((prev) => !prev);
            }}
          >
            {showFullDetails ? dict.riverHideFullDetailsBtn : dict.riverShowFullDetailsBtn}
          </button>
        }
      />

      {filteredGroups.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.riverEmptyHint}
        </p>
      ) : (
        <>
          <div className="cross-year-basis-sections">
            {groupedByBasis.map((section, sIdx) => {
              const secId = `river-${params.groupBy}-${section.basis}`;
              const isExpandedAll = expandedBasisLists.has(section.basis);
              const visibleSlice = isExpandedAll ? section.items : section.items.slice(0, 12);
              const hasMore = section.items.length > 12;
              const hideHeader = shouldHideSingleMatchedHeader(
                groupedByBasis.length,
                activeFilterLabel,
                section.label,
              );
              const showBridgeSuffix = params.groupBy !== "basis";
              const showYearUnit = params.groupBy !== "year_count";

              return (
                <CollapsibleTopicSection
                  key={secId}
                  id={secId}
                  heading={section.label}
                  count={section.items.length}
                  hideHeader={hideHeader}
                  headingTag="h4"
                  dir={dir}
                  collapsed={collapseState.collapsedSections.has(secId)}
                  onToggle={collapseState.toggleSection}
                  marginTop={sIdx > 0 ? "0.75rem" : undefined}
                >
                  <div className="cross-year-group-strip" dir="rtl">
                    {visibleSlice.map((grp) => {
                      const isSelected = activeGroup?.groupId === grp.groupId;
                      const metaParts: string[] = [];
                      if (showYearUnit) metaParts.push(`${String(resolveDistinctYearCount(grp))} ${dict.riverYearsUnit}`);
                      if (showBridgeSuffix && grp.isCalendarBridge) metaParts.push(dict.riverCalendarBridgeTag);
                      return (
                        <button
                          key={grp.groupId}
                          type="button"
                          className={`cross-year-group-pill${isSelected ? " active" : ""}${grp.isCalendarBridge ? " is-bridge" : ""}`}
                          aria-pressed={isSelected}
                          data-cross-year-group={grp.groupId}
                          onClick={() => {
                            setSelectedGroupId(grp.groupId);
                            setMobileYearKey("");
                            setHoveredMaamarId(null);
                            setSelectedMaamarId(null);
                          }}
                        >
                          <span className="cross-year-group-title" dir="rtl">
                            {grp.titleHe}
                          </span>
                          {metaParts.length > 0 && (
                            <span className="cross-year-group-meta" dir={dir}>
                              {metaParts.join(" · ")}
                            </span>
                          )}
                        </button>
                      );
                    })}
                    {hasMore && (
                      <button
                        type="button"
                        className="subtle-btn"
                        dir={dir}
                        onClick={() => {
                          setExpandedBasisLists((prev) => {
                            const next = new Set(prev);
                            if (next.has(section.basis)) next.delete(section.basis);
                            else next.add(section.basis);
                            return next;
                          });
                        }}
                      >
                        {isExpandedAll
                          ? dict.topicsShowLessInGroup
                          : dict.topicsShowAllInGroup(section.items.length)}
                      </button>
                    )}
                  </div>
                </CollapsibleTopicSection>
              );
            })}
          </div>

          {activeGroup !== null && (
            <div className="cross-year-stage index-card" data-active-group={activeGroup.groupId}>
              <div className="cross-year-stage-head" dir={dir}>
                <div>
                  <h4 className="cross-year-active-title" dir="rtl">
                    {activeGroup.titleHe}
                  </h4>
                  <div className="cross-year-active-meta" dir={dir}>
                    <span>{activeGroup.yearSpanLabelHe}</span>
                    {activeGroup.isCalendarBridge && (
                      <span className="occ-chip era">{dict.riverCalendarBridgeTag}</span>
                    )}
                  </div>
                </div>
                <div className="cross-year-legend" dir={dir}>
                  <span className="river-legend-item is-selfref">
                    <span className="river-swatch is-selfref" aria-hidden="true" />
                    {dict.riverLegendSelfRef}
                  </span>
                  <span className="river-legend-item is-evolution">
                    <span className="river-swatch is-evolution" aria-hidden="true" />
                    {dict.riverLegendEvolution}
                  </span>
                </div>
              </div>

              <div className="cross-year-river-panel" data-river-panel="1" dir={dir}>
                  <div className="river-svg-scroll" dir="ltr">
                    <svg
                      className="river-timeline-svg"
                      viewBox={`0 0 ${String(RIVER_SVG_W)} ${String(effectiveSvgH)}`}
                      role="group"
                      aria-label={dict.riverSvgAria(activeGroup.titleHe)}
                    >
                      <defs>
                        <marker
                          id={`${markerBaseId}-self_ref`}
                          viewBox="0 0 8 6"
                          refX="6.5"
                          refY="3"
                          markerWidth="6.5"
                          markerHeight="5"
                          orient="auto"
                        >
                          <path d="M0,0 L8,3 L0,6 Z" className="river-arrow-head is-self_ref" />
                        </marker>
                        <marker
                          id={`${markerBaseId}-cross_year_evolution`}
                          viewBox="0 0 8 6"
                          refX="6.5"
                          refY="3"
                          markerWidth="6.5"
                          markerHeight="5"
                          orient="auto"
                        >
                          <path
                            d="M0,0 L8,3 L0,6 Z"
                            className="river-arrow-head is-cross_year_evolution"
                          />
                        </marker>
                        <marker
                          id={`${markerBaseId}-calendar_bridge`}
                          viewBox="0 0 8 6"
                          refX="6.5"
                          refY="3"
                          markerWidth="6.5"
                          markerHeight="5"
                          orient="auto"
                        >
                          <path
                            d="M0,0 L8,3 L0,6 Z"
                            className="river-arrow-head is-calendar_bridge"
                          />
                        </marker>
                      </defs>

                      {/* 3 Historical Era Bands stacked vertically (backgrounds behind spine & curves) */}
                      {sochBand !== undefined && (
                        <rect
                          x={8}
                          y={sochBand.top}
                          width={RIVER_SVG_W - 16}
                          height={Math.max(0, sochBand.bottom - sochBand.top)}
                          rx={6}
                          className="river-era-band is-sochatchov"
                        />
                      )}
                      {lodzBand !== undefined && (
                        <rect
                          x={8}
                          y={lodzBand.top}
                          width={RIVER_SVG_W - 16}
                          height={Math.max(0, lodzBand.bottom - lodzBand.top)}
                          rx={6}
                          className="river-era-band is-lodz"
                        />
                      )}
                      {otwBand !== undefined && (
                        <rect
                          x={8}
                          y={otwBand.top}
                          width={RIVER_SVG_W - 16}
                          height={Math.max(0, otwBand.bottom - otwBand.top)}
                          rx={6}
                          className="river-era-band is-otwock"
                        />
                      )}

                      {/* Main vertical timeline spine */}
                      <line
                        x1={RIVER_SPINE_X}
                        y1={sochBand?.nodeTop ?? 36}
                        x2={RIVER_SPINE_X}
                        y2={otwBand?.nodeBottom ?? effectiveSvgH - 20}
                        className="river-baseline"
                      />

                      {/* Evolution / Calendar Bridge / Explicit Self-Ref curves with directional arrowheads */}
                      {activeGroup.edges.map((edge, idx) => {
                        const pFrom = riverPoints.get(edge.fromMaamarId);
                        const pTo = riverPoints.get(edge.toMaamarId);
                        if (pFrom === undefined || pTo === undefined) return null;
                        const archDir = edge.kind === "self_ref" ? 1 : -1;
                        const sameYear = Math.abs(pFrom.y - pTo.y) < 4;
                        const archSpan = Math.min(44, 18 + Math.abs(pFrom.y - pTo.y) * 0.12);
                        const ctrlX = sameYear
                          ? (pFrom.x + pTo.x) / 2
                          : Math.max(92, Math.min(182, (pFrom.x + pTo.x) / 2 + archDir * archSpan));
                        const midY = sameYear ? pFrom.y + archDir * 18 : (pFrom.y + pTo.y) / 2;
                        const { ex, ey } = shortenQuadEnd(
                          pFrom.x,
                          pFrom.y,
                          ctrlX,
                          midY,
                          pTo.x,
                          pTo.y,
                          9.5,
                        );
                        const pathD = `M ${String(pFrom.x)} ${String(pFrom.y)} Q ${String(ctrlX)} ${String(midY)}, ${String(ex)} ${String(ey)}`;
                        const isEdgeLit =
                          activeHighlightId !== null &&
                          (edge.fromMaamarId === activeHighlightId ||
                            edge.toMaamarId === activeHighlightId);
                        return (
                          <path
                            key={`${edge.id}-${String(idx)}`}
                            d={pathD}
                            fill="none"
                            markerEnd={`url(#${markerBaseId}-${edge.kind})`}
                            className={`river-curve is-${edge.kind}${isEdgeLit ? " is-highlighted" : ""}`}
                            data-river-edge-kind={edge.kind}
                          />
                        );
                      })}

                      {/* Fallback chronological thread when no explicit edges exist */}
                      {activeGroup.edges.length === 0 &&
                        sortedRows.slice(0, -1).map((row, idx) => {
                          const nextRow = sortedRows[idx + 1];
                          if (nextRow === undefined) return null;
                          const pA = riverPoints.get(row.maamarId);
                          const pB = riverPoints.get(nextRow.maamarId);
                          if (pA === undefined || pB === undefined) return null;
                          const sameYear = Math.abs(pA.y - pB.y) < 4;
                          const ctrlX = sameYear ? (pA.x + pB.x) / 2 : Math.min(pA.x, pB.x) - 24;
                          const midY = sameYear ? pA.y + 22 : (pA.y + pB.y) / 2;
                          const { ex, ey } = shortenQuadEnd(
                            pA.x,
                            pA.y,
                            ctrlX,
                            midY,
                            pB.x,
                            pB.y,
                            9.5,
                          );
                          const isEdgeLit =
                            activeHighlightId !== null &&
                            (row.maamarId === activeHighlightId ||
                              nextRow.maamarId === activeHighlightId);
                          return (
                            <path
                              key={`seq-${row.maamarId}-${nextRow.maamarId}`}
                              d={`M ${String(pA.x)} ${String(pA.y)} Q ${String(ctrlX)} ${String(midY)}, ${String(ex)} ${String(ey)}`}
                              fill="none"
                              markerEnd={`url(#${markerBaseId}-cross_year_evolution)`}
                              className={`river-curve is-cross_year_evolution${isEdgeLit ? " is-highlighted" : ""}`}
                              data-river-edge-kind="cross_year_evolution"
                            />
                          );
                        })}

                      {/* Interactive Year nodes */}
                      {sortedRows.map((row) => {
                        const pt = riverPoints.get(row.maamarId);
                        if (pt === undefined) return null;
                        const isLit = activeHighlightId === row.maamarId;
                        const isSelected = selectedMaamarId === row.maamarId;
                        const yrLbl = yearDisplayUi(uiLang, row.yearHe, row.yearNum);
                        return (
                          <g
                            key={row.maamarId}
                            className={`river-node-group${isLit ? " is-highlighted" : ""}`}
                            data-river-node={row.maamarId}
                            role="button"
                            tabIndex={0}
                            aria-label={`${yrLbl} — ${row.headerHe}`}
                            aria-pressed={isSelected}
                            onMouseEnter={() => {
                              setHoveredMaamarId(row.maamarId);
                            }}
                            onMouseLeave={() => {
                              setHoveredMaamarId((prev) => (prev === row.maamarId ? null : prev));
                            }}
                            onFocus={() => {
                              setHoveredMaamarId(row.maamarId);
                            }}
                            onBlur={() => {
                              setHoveredMaamarId((prev) => (prev === row.maamarId ? null : prev));
                            }}
                            onClick={() => {
                              setSelectedMaamarId(row.maamarId);
                              setMobileYearKey(row.maamarId);
                              scrollToMaamarBox(row.maamarId, "center");
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                setSelectedMaamarId(row.maamarId);
                                setMobileYearKey(row.maamarId);
                                scrollToMaamarBox(row.maamarId, "center");
                              }
                            }}
                          >
                            <circle cx={pt.x} cy={pt.y} r={7} className="river-node-hit" />
                            {isLit && (
                              <circle
                                cx={pt.x}
                                cy={pt.y}
                                r={10.5}
                                className={`river-node-ring is-${row.eraBand}`}
                              />
                            )}
                            <circle
                              cx={pt.x}
                              cy={pt.y}
                              r={isLit ? 7.5 : 6.5}
                              className={`river-node-dot is-${row.eraBand}`}
                            />
                          </g>
                        );
                      })}

                      {/* Era band labels painted AFTER curves with halo stroke so crossing curves never obscure them */}
                      {sochBand !== undefined && (
                        <text
                          x={RIVER_SVG_W / 2}
                          y={sochBand.top + 15}
                          textAnchor="middle"
                          className="river-era-label"
                        >
                          {dict.riverEraSochatchov}
                        </text>
                      )}
                      {lodzBand !== undefined && (
                        <text
                          x={RIVER_SVG_W / 2}
                          y={lodzBand.top + 15}
                          textAnchor="middle"
                          className="river-era-label"
                        >
                          {dict.riverEraLodz}
                        </text>
                      )}
                      {otwBand !== undefined && (
                        <text
                          x={RIVER_SVG_W / 2}
                          y={otwBand.top + 15}
                          textAnchor="middle"
                          className="river-era-label"
                        >
                          {dict.riverEraOtwock}
                        </text>
                      )}

                      {/* Single crisp label per unique year (zero stacked overlaps) */}
                      {riverYearHeaders.map((hdr) => {
                        const yrDisp = yearDisplayUi(uiLang, hdr.yearHe, hdr.yearNum);
                        const lbl = hdr.count > 1 ? `${yrDisp} (${String(hdr.count)})` : yrDisp;
                        return (
                          <text
                            key={`yr-lbl-${String(hdr.yearNum)}`}
                            x={hdr.labelX}
                            y={hdr.y + 4}
                            textAnchor="end"
                            className="river-node-year"
                          >
                            {lbl}
                          </text>
                        );
                      })}

                      {/* Vertical axis boundary ticks in dedicated right margin lane: 5670 (top) -> 5686 (bottom) */}
                      <text
                        x={RIVER_SVG_W - 14}
                        y={yearToVerticalY(5670, verticalBands) + 4}
                        textAnchor="end"
                        className="river-axis-tick"
                      >
                        "עת״ר"
                      </text>
                      <text
                        x={RIVER_SVG_W - 14}
                        y={yearToVerticalY(5675, verticalBands) + 4}
                        textAnchor="end"
                        className="river-axis-tick"
                      >
                        "תער״ה"
                      </text>
                      <text
                        x={RIVER_SVG_W - 14}
                        y={yearToVerticalY(5679, verticalBands) + 4}
                        textAnchor="end"
                        className="river-axis-tick"
                      >
                        "עטר״ת"
                      </text>
                      <text
                        x={RIVER_SVG_W - 14}
                        y={yearToVerticalY(5686, verticalBands) + 4}
                        textAnchor="end"
                        className="river-axis-tick"
                      >
                        "תרפ״ו"
                      </text>
                    </svg>
                  </div>

                  {/* Interactive vertical stack of source cards beside the vertical SVG river */}
                  <div className="river-cards-rail" dir={dir}>
                    {sortedRows.map((row, idx) => {
                      const te = tocById[row.maamarId];
                      const secLbl = sectionTitleUi(
                        uiLang,
                        row.sectionId,
                        te?.section_title_he ?? row.sectionTitleHe,
                      );
                      const yrLbl = yearDisplayUi(uiLang, row.yearHe, row.yearNum);
                      const isLit = activeHighlightId === row.maamarId;
                      return (
                        <a
                          key={row.maamarId}
                          href={renderMaamarHref(row.maamarId)}
                          className={`river-stop-card is-${row.eraBand}${isLit ? " is-river-highlighted" : ""}`}
                          data-river-maamar={row.maamarId}
                          onMouseEnter={() => {
                            setHoveredMaamarId(row.maamarId);
                          }}
                          onMouseLeave={() => {
                            setHoveredMaamarId((prev) => (prev === row.maamarId ? null : prev));
                          }}
                          onFocus={() => {
                            setHoveredMaamarId(row.maamarId);
                          }}
                          onBlur={() => {
                            setHoveredMaamarId((prev) => (prev === row.maamarId ? null : prev));
                          }}
                          onClick={(e) => {
                            launchRiverTrail(e, idx);
                          }}
                        >
                          <div className="river-stop-meta" dir={dir}>
                            <strong>{yrLbl}</strong>
                            <span> · {secLbl}</span>
                            <span className="river-era-chip">
                              {bandLabel(row.eraBand, uiLang)}
                            </span>
                          </div>
                          <div className="river-stop-title" dir="rtl">
                            {row.headerHe}
                          </div>
                          {row.coreYesodHe !== "" && (
                            <div className="river-stop-yesod" dir="rtl">
                              {row.coreYesodHe}
                            </div>
                          )}
                        </a>
                      );
                    })}
                  </div>
                </div>

              {showFullDetails && (
                <div className="cross-year-matrix-panel" data-matrix-panel="1">
                  {/* Desktop Side-by-Side Chronological RTL Columns */}
                  <div className="matrix-desktop-scroll" dir="rtl">
                    <div
                      className="matrix-columns-grid"
                      style={{
                        gridTemplateColumns: `repeat(${String(Math.max(1, sortedRows.length))}, minmax(220px, 1fr))`,
                      }}
                    >
                      {sortedRows.map((row, idx) => {
                        const te = tocById[row.maamarId];
                        const secLbl = sectionTitleUi(
                          uiLang,
                          row.sectionId,
                          te?.section_title_he ?? row.sectionTitleHe,
                        );
                        const yrLbl = yearDisplayUi(uiLang, row.yearHe, row.yearNum);
                        const isLit = activeHighlightId === row.maamarId;
                        return (
                          <article
                            key={row.maamarId}
                            className={`matrix-year-col is-${row.eraBand}${isLit ? " is-river-highlighted" : ""}`}
                            data-matrix-col={row.maamarId}
                            onMouseEnter={() => {
                              setHoveredMaamarId(row.maamarId);
                            }}
                            onMouseLeave={() => {
                              setHoveredMaamarId((prev) => (prev === row.maamarId ? null : prev));
                            }}
                          >
                            <header className="matrix-col-head">
                              <div className="matrix-col-year-row" dir={dir}>
                                <span className="matrix-year-badge">{yrLbl}</span>
                                <span className="river-era-chip">
                                  {bandLabel(row.eraBand, uiLang)}
                                </span>
                              </div>
                              <a
                                className="matrix-col-link"
                                href={renderMaamarHref(row.maamarId)}
                                dir="rtl"
                                onClick={(e) => {
                                  launchRiverTrail(e, idx);
                                }}
                              >
                                {row.headerHe}
                              </a>
                              <div className="matrix-col-sec" dir={dir}>
                                {secLbl}
                              </div>
                            </header>

                            <dl className="matrix-facets-dl">
                              <div className="matrix-facet-row">
                                <dt dir={dir}>{dict.matrixFacetCatalyst}</dt>
                                <dd dir="rtl">{row.openingCatalystHe || "—"}</dd>
                              </div>
                              <div className="matrix-facet-row">
                                <dt dir={dir}>{dict.matrixFacetKushya}</dt>
                                <dd dir="rtl">{row.kushyaHe || "—"}</dd>
                              </div>
                              <div className="matrix-facet-row">
                                <dt dir={dir}>{dict.matrixFacetYesod}</dt>
                                <dd dir="rtl">{row.coreYesodHe || "—"}</dd>
                              </div>
                              <div className="matrix-facet-row">
                                <dt dir={dir}>{dict.matrixFacetAvodah}</dt>
                                <dd dir="rtl">{row.avodahHe || "—"}</dd>
                              </div>
                              <div className="matrix-facet-row">
                                <dt dir={dir}>{dict.matrixFacetCitations}</dt>
                                <dd dir="rtl">
                                  {row.sharedAnchorsHe.length > 0 && (
                                    <div className="matrix-anchor-group">
                                      <span className="matrix-anchor-label" dir={dir}>
                                        {dict.matrixSharedCitations}:
                                      </span>{" "}
                                      {row.sharedAnchorsHe.slice(0, 4).join(" · ")}
                                    </div>
                                  )}
                                  {row.uniqueAnchorsHe.length > 0 && (
                                    <div className="matrix-anchor-group is-unique">
                                      <span className="matrix-anchor-label" dir={dir}>
                                        {dict.matrixUniqueCitations}:
                                      </span>{" "}
                                      {row.uniqueAnchorsHe.slice(0, 4).join(" · ")}
                                    </div>
                                  )}
                                  {row.sharedAnchorsHe.length === 0 &&
                                    row.uniqueAnchorsHe.length === 0 &&
                                    "—"}
                                </dd>
                              </div>
                            </dl>
                          </article>
                        );
                      })}
                    </div>
                  </div>

                  {/* Mobile (< 768px) Year-Pill Switcher */}
                  <div className="matrix-mobile-switcher" data-matrix-mobile="1">
                    <div
                      className="filter-pills matrix-mobile-pills"
                      role="tablist"
                      aria-label={dict.matrixMobileYearTabsAria}
                      dir="rtl"
                    >
                      {sortedRows.map((row) => {
                        const selected = activeMobileRow?.maamarId === row.maamarId;
                        const yrLbl = yearDisplayUi(uiLang, row.yearHe, row.yearNum);
                        return (
                          <button
                            key={`mob-${row.maamarId}`}
                            type="button"
                            role="tab"
                            aria-selected={selected}
                            className={`pill-filter${selected ? " active" : ""}`}
                            onClick={() => {
                              setMobileYearKey(row.maamarId);
                            }}
                          >
                            {yrLbl}
                          </button>
                        );
                      })}
                    </div>

                    {activeMobileRow !== null && (
                      <article
                        className={`matrix-year-col is-mobile-active is-${activeMobileRow.eraBand}`}
                        role="tabpanel"
                      >
                        <header className="matrix-col-head">
                          <div className="matrix-col-year-row" dir={dir}>
                            <span className="matrix-year-badge">
                              {yearDisplayUi(
                                uiLang,
                                activeMobileRow.yearHe,
                                activeMobileRow.yearNum,
                              )}
                            </span>
                            <span className="river-era-chip">
                              {bandLabel(activeMobileRow.eraBand, uiLang)}
                            </span>
                          </div>
                          <a
                            className="matrix-col-link"
                            href={renderMaamarHref(activeMobileRow.maamarId)}
                            dir="rtl"
                            onClick={(e) => {
                              const idx = sortedRows.findIndex(
                                (r) => r.maamarId === activeMobileRow.maamarId,
                              );
                              launchRiverTrail(e, idx >= 0 ? idx : 0);
                            }}
                          >
                            {activeMobileRow.headerHe}
                          </a>
                        </header>

                        <dl className="matrix-facets-dl">
                          <div className="matrix-facet-row">
                            <dt dir={dir}>{dict.matrixFacetCatalyst}</dt>
                            <dd dir="rtl">{activeMobileRow.openingCatalystHe || "—"}</dd>
                          </div>
                          <div className="matrix-facet-row">
                            <dt dir={dir}>{dict.matrixFacetKushya}</dt>
                            <dd dir="rtl">{activeMobileRow.kushyaHe || "—"}</dd>
                          </div>
                          <div className="matrix-facet-row">
                            <dt dir={dir}>{dict.matrixFacetYesod}</dt>
                            <dd dir="rtl">{activeMobileRow.coreYesodHe || "—"}</dd>
                          </div>
                          <div className="matrix-facet-row">
                            <dt dir={dir}>{dict.matrixFacetAvodah}</dt>
                            <dd dir="rtl">{activeMobileRow.avodahHe || "—"}</dd>
                          </div>
                          <div className="matrix-facet-row">
                            <dt dir={dir}>{dict.matrixFacetCitations}</dt>
                            <dd dir="rtl">
                              {activeMobileRow.sharedAnchorsHe.length > 0 && (
                                <div className="matrix-anchor-group">
                                  <span className="matrix-anchor-label" dir={dir}>
                                    {dict.matrixSharedCitations}:
                                  </span>{" "}
                                  {activeMobileRow.sharedAnchorsHe.slice(0, 4).join(" · ")}
                                </div>
                              )}
                              {activeMobileRow.uniqueAnchorsHe.length > 0 && (
                                <div className="matrix-anchor-group is-unique">
                                  <span className="matrix-anchor-label" dir={dir}>
                                    {dict.matrixUniqueCitations}:
                                  </span>{" "}
                                  {activeMobileRow.uniqueAnchorsHe.slice(0, 4).join(" · ")}
                                </div>
                              )}
                            </dd>
                          </div>
                        </dl>
                      </article>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
});
