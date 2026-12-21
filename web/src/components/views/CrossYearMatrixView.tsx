import { memo, useCallback, useId, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import {
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { TocEntry, UiLang } from "../../types/corpus.ts";
import { RiverIcon } from "../common/Icons.tsx";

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
  readonly anchorRef?: string;
  readonly isCalendarBridge: boolean;
  readonly sectionsInvolved: readonly string[];
  readonly yearSpanLabelHe: string;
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
const RIVER_SVG_W = 860;
const RIVER_SVG_H = 210;
const RIVER_PAD_X = 48;

/**
 * Map a Hebrew year (`5670..5686`) onto an RTL horizontal axis:
 * `5670` starts on the RIGHT (`RIVER_SVG_W - RIVER_PAD_X`),
 * `5686` flows to the LEFT (`RIVER_PAD_X`).
 */
function yearToRtlX(yearNum: number): number {
  const clamped = Math.max(RIVER_MIN_YEAR, Math.min(RIVER_MAX_YEAR, yearNum));
  const t = (clamped - RIVER_MIN_YEAR) / (RIVER_MAX_YEAR - RIVER_MIN_YEAR);
  return Math.round(RIVER_SVG_W - RIVER_PAD_X - t * (RIVER_SVG_W - RIVER_PAD_X * 2));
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
  const [bridgesOnly, setBridgesOnly] = useState(false);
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

  const filteredGroups = useMemo(() => {
    const qClean = q.trim().toLowerCase();
    return groups.filter((g) => {
      if (bridgesOnly && !g.isCalendarBridge) return false;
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
  }, [bridgesOnly, groups, q]);

  const activeGroup = useMemo<CrossYearGroupView | null>(() => {
    if (filteredGroups.length === 0) return null;
    if (selectedGroupId !== null) {
      const hit = filteredGroups.find((g) => g.groupId === selectedGroupId);
      if (hit !== undefined) return hit;
    }
    if (initialGroupId !== null) {
      const initHit = filteredGroups.find((g) => g.groupId === initialGroupId);
      if (initHit !== undefined) return initHit;
    }
    return filteredGroups[0] ?? null;
  }, [filteredGroups, initialGroupId, selectedGroupId]);

  const sortedRows = useMemo<readonly CrossYearRowView[]>(() => {
    if (activeGroup === null) return [];
    return [...activeGroup.rows].sort((a, b) => a.yearNum - b.yearNum);
  }, [activeGroup]);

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
      readonly x: number;
      readonly labelY: number;
      readonly count: number;
    }[] = [];
    for (const [yearNum, rowsInYear] of byYear.entries()) {
      const x = yearToRtlX(yearNum);
      const count = rowsInYear.length;
      const step = count <= 1 ? 0 : Math.min(22, 84 / (count - 1));
      const startY = 118 - ((count - 1) * step) / 2;
      let minY = 118;
      for (let i = 0; i < rowsInYear.length; i += 1) {
        const row = rowsInYear[i];
        if (row === undefined) continue;
        const y = Math.max(66, Math.min(RIVER_SVG_H - 42, startY + i * step));
        if (y < minY) minY = y;
        map.set(row.maamarId, { x, y, row });
      }
      const firstRow = rowsInYear[0];
      if (firstRow !== undefined) {
        headers.push({
          yearNum,
          yearHe: firstRow.yearHe,
          x,
          labelY: Math.max(48, minY - 12),
          count,
        });
      }
    }
    return { riverPoints: map, riverYearHeaders: headers };
  }, [sortedRows]);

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

  const sochLeft = yearToRtlX(5674) - 18;
  const sochRight = RIVER_SVG_W - 12;
  const lodzLeft = yearToRtlX(5678) - 18;
  const lodzRight = sochLeft;
  const otwLeft = 12;
  const otwRight = lodzLeft;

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
          <h3 className="graph-section-heading" dir={dir} style={{ margin: 0 }}>
            <RiverIcon size={17} /> <span>{dict.riverHeading}</span>
          </h3>
          <p className="cross-year-subtitle" dir={dir}>
            {dict.riverSubtitle}
          </p>
        </div>

        <div className="cross-year-controls" dir={dir}>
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

          <button
            type="button"
            className={`pill-filter${bridgesOnly ? " active" : ""}`}
            aria-pressed={bridgesOnly}
            data-filter-calendar-bridges="1"
            onClick={() => {
              setBridgesOnly((prev) => !prev);
            }}
          >
            {dict.riverBridgesOnlyBtn}
          </button>
        </div>
      </div>

      {filteredGroups.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.riverEmptyHint}
        </p>
      ) : (
        <>
          <div className="cross-year-group-strip" dir="rtl">
            {filteredGroups.slice(0, 36).map((grp) => {
              const isSelected = activeGroup?.groupId === grp.groupId;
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
                  <span className="cross-year-group-meta" dir={dir}>
                    {grp.rows.length} {dict.riverYearsUnit}
                    {grp.isCalendarBridge ? ` · ${dict.riverCalendarBridgeTag}` : ""}
                  </span>
                </button>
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

              <div className="cross-year-river-panel" data-river-panel="1">
                  <div className="river-svg-scroll">
                    <svg
                      className="river-timeline-svg"
                      viewBox={`0 0 ${String(RIVER_SVG_W)} ${String(RIVER_SVG_H)}`}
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

                      {/* 3 Historical Era Bands (RTL: Sochatchov right -> Lodz center -> Otwock left) */}
                      <rect
                        x={sochLeft}
                        y={10}
                        width={Math.max(0, sochRight - sochLeft)}
                        height={RIVER_SVG_H - 36}
                        rx={6}
                        className="river-era-band is-sochatchov"
                      />
                      <rect
                        x={lodzLeft}
                        y={10}
                        width={Math.max(0, lodzRight - lodzLeft)}
                        height={RIVER_SVG_H - 36}
                        rx={6}
                        className="river-era-band is-lodz"
                      />
                      <rect
                        x={otwLeft}
                        y={10}
                        width={Math.max(0, otwRight - otwLeft)}
                        height={RIVER_SVG_H - 36}
                        rx={6}
                        className="river-era-band is-otwock"
                      />

                      <text
                        x={(sochLeft + sochRight) / 2}
                        y={28}
                        textAnchor="middle"
                        className="river-era-label"
                      >
                        {dict.riverEraSochatchov}
                      </text>
                      <text
                        x={(lodzLeft + lodzRight) / 2}
                        y={28}
                        textAnchor="middle"
                        className="river-era-label"
                      >
                        {dict.riverEraLodz}
                      </text>
                      <text
                        x={(otwLeft + otwRight) / 2}
                        y={28}
                        textAnchor="middle"
                        className="river-era-label"
                      >
                        {dict.riverEraOtwock}
                      </text>

                      {/* Main horizontal RTL baseline */}
                      <line
                        x1={RIVER_PAD_X - 10}
                        y1={112}
                        x2={RIVER_SVG_W - RIVER_PAD_X + 10}
                        y2={112}
                        className="river-baseline"
                      />

                      {/* Evolution / Calendar Bridge / Explicit Self-Ref curves with directional arrowheads */}
                      {activeGroup.edges.map((edge, idx) => {
                        const pFrom = riverPoints.get(edge.fromMaamarId);
                        const pTo = riverPoints.get(edge.toMaamarId);
                        if (pFrom === undefined || pTo === undefined) return null;
                        const archDir = edge.kind === "self_ref" ? -1 : 1;
                        const sameYear = Math.abs(pFrom.x - pTo.x) < 4;
                        const midX = sameYear ? pFrom.x + archDir * 30 : (pFrom.x + pTo.x) / 2;
                        const archSpan = Math.min(62, 24 + Math.abs(pFrom.x - pTo.x) * 0.14);
                        const ctrlY = sameYear
                          ? (pFrom.y + pTo.y) / 2
                          : (pFrom.y + pTo.y) / 2 + archDir * archSpan;
                        const { ex, ey } = shortenQuadEnd(
                          pFrom.x,
                          pFrom.y,
                          midX,
                          ctrlY,
                          pTo.x,
                          pTo.y,
                          9.5,
                        );
                        const pathD = `M ${String(pFrom.x)} ${String(pFrom.y)} Q ${String(midX)} ${String(ctrlY)}, ${String(ex)} ${String(ey)}`;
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
                          const sameYear = Math.abs(pA.x - pB.x) < 4;
                          const midX = sameYear ? pA.x + 28 : (pA.x + pB.x) / 2;
                          const ctrlY = sameYear ? (pA.y + pB.y) / 2 : Math.min(pA.y, pB.y) + 26;
                          const { ex, ey } = shortenQuadEnd(
                            pA.x,
                            pA.y,
                            midX,
                            ctrlY,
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
                              d={`M ${String(pA.x)} ${String(pA.y)} Q ${String(midX)} ${String(ctrlY)}, ${String(ex)} ${String(ey)}`}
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
                              scrollToMaamarBox(row.maamarId, "nearest");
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
                            <circle cx={pt.x} cy={pt.y} r={14} className="river-node-hit" />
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

                      {/* Single crisp label per unique year (zero stacked overlaps) */}
                      {riverYearHeaders.map((hdr) => {
                        const yrDisp = yearDisplayUi(uiLang, hdr.yearHe, hdr.yearNum);
                        const lbl = hdr.count > 1 ? `${yrDisp} (${String(hdr.count)})` : yrDisp;
                        return (
                          <text
                            key={`yr-lbl-${String(hdr.yearNum)}`}
                            x={hdr.x}
                            y={hdr.labelY}
                            textAnchor="middle"
                            className="river-node-year"
                          >
                            {lbl}
                          </text>
                        );
                      })}

                      {/* Axis boundary ticks: 5670 (right) -> 5686 (left) */}
                      <text
                        x={yearToRtlX(5670)}
                        y={RIVER_SVG_H - 8}
                        textAnchor="middle"
                        className="river-axis-tick"
                      >
                        {uiLang === "en" ? "5670 (1910)" : "תר״ע"}
                      </text>
                      <text
                        x={yearToRtlX(5675)}
                        y={RIVER_SVG_H - 8}
                        textAnchor="middle"
                        className="river-axis-tick"
                      >
                        {uiLang === "en" ? "5675 (1915)" : "תער״ה"}
                      </text>
                      <text
                        x={yearToRtlX(5679)}
                        y={RIVER_SVG_H - 8}
                        textAnchor="middle"
                        className="river-axis-tick"
                      >
                        {uiLang === "en" ? "5679 (1919)" : "תער״ט"}
                      </text>
                      <text
                        x={yearToRtlX(5686)}
                        y={RIVER_SVG_H - 8}
                        textAnchor="middle"
                        className="river-axis-tick"
                      >
                        {uiLang === "en" ? "5686 (1926)" : "תרפ״ו"}
                      </text>
                    </svg>
                  </div>

                  {/* Interactive RTL chronological node cards below the SVG river */}
                  <div className="river-cards-rail" dir="rtl">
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
