import { memo, useMemo, useState, type ReactNode } from "react";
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

  const [displayMode, setDisplayMode] = useState<"river" | "matrix">("river");
  const [bridgesOnly, setBridgesOnly] = useState(false);
  const [selectedGroupId, setSelectedGroupId] = useState<string | null>(initialGroupId);
  const [mobileYearKey, setMobileYearKey] = useState<string>("");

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
          <div className="filter-pills" role="tablist" aria-label={dict.riverModeToggleAria}>
            <button
              type="button"
              role="tab"
              aria-selected={displayMode === "river"}
              data-cross-year-mode="river"
              className={`pill-filter${displayMode === "river" ? " active" : ""}`}
              onClick={() => {
                setDisplayMode("river");
              }}
            >
              {dict.riverModeLabel}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={displayMode === "matrix"}
              data-cross-year-mode="matrix"
              className={`pill-filter${displayMode === "matrix" ? " active" : ""}`}
              onClick={() => {
                setDisplayMode("matrix");
              }}
            >
              {dict.matrixModeLabel}
            </button>
          </div>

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

              {displayMode === "river" && (
                <div className="cross-year-river-panel" data-river-panel="1">
                  <div className="river-svg-scroll">
                    <svg
                      className="river-timeline-svg"
                      viewBox={`0 0 ${String(RIVER_SVG_W)} ${String(RIVER_SVG_H)}`}
                      role="img"
                      aria-label={dict.riverSvgAria(activeGroup.titleHe)}
                    >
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

                      {/* Evolution / Calendar Bridge / Explicit Self-Ref curves */}
                      {activeGroup.edges.map((edge, idx) => {
                        const pFrom = riverPoints.get(edge.fromMaamarId);
                        const pTo = riverPoints.get(edge.toMaamarId);
                        if (pFrom === undefined || pTo === undefined) return null;
                        const midX = (pFrom.x + pTo.x) / 2;
                        const archDir = edge.kind === "self_ref" ? -1 : 1;
                        const archSpan = Math.min(62, 24 + Math.abs(pFrom.x - pTo.x) * 0.14);
                        const ctrlY = (pFrom.y + pTo.y) / 2 + archDir * archSpan;
                        const pathD = `M ${String(pFrom.x)} ${String(pFrom.y)} Q ${String(midX)} ${String(ctrlY)}, ${String(pTo.x)} ${String(pTo.y)}`;
                        return (
                          <path
                            key={`${edge.id}-${String(idx)}`}
                            d={pathD}
                            fill="none"
                            className={`river-curve is-${edge.kind}`}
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
                          const midX = (pA.x + pB.x) / 2;
                          const ctrlY = Math.min(pA.y, pB.y) + 26;
                          return (
                            <path
                              key={`seq-${row.maamarId}-${nextRow.maamarId}`}
                              d={`M ${String(pA.x)} ${String(pA.y)} Q ${String(midX)} ${String(ctrlY)}, ${String(pB.x)} ${String(pB.y)}`}
                              fill="none"
                              className="river-curve is-cross_year_evolution"
                              data-river-edge-kind="cross_year_evolution"
                            />
                          );
                        })}

                      {/* Year nodes */}
                      {sortedRows.map((row) => {
                        const pt = riverPoints.get(row.maamarId);
                        if (pt === undefined) return null;
                        return (
                          <g key={row.maamarId} className="river-node-group">
                            <circle
                              cx={pt.x}
                              cy={pt.y}
                              r={6.5}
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
                    {sortedRows.map((row) => {
                      const te = tocById[row.maamarId];
                      const secLbl = sectionTitleUi(
                        uiLang,
                        row.sectionId,
                        te?.section_title_he ?? row.sectionTitleHe,
                      );
                      const yrLbl = yearDisplayUi(uiLang, row.yearHe, row.yearNum);
                      return (
                        <a
                          key={row.maamarId}
                          href={renderMaamarHref(row.maamarId)}
                          className={`river-stop-card is-${row.eraBand}`}
                          data-river-maamar={row.maamarId}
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
              )}

              {displayMode === "matrix" && (
                <div className="cross-year-matrix-panel" data-matrix-panel="1">
                  {/* Desktop Side-by-Side Chronological RTL Columns */}
                  <div className="matrix-desktop-scroll" dir="rtl">
                    <div
                      className="matrix-columns-grid"
                      style={{
                        gridTemplateColumns: `repeat(${String(Math.max(1, sortedRows.length))}, minmax(220px, 1fr))`,
                      }}
                    >
                      {sortedRows.map((row) => {
                        const te = tocById[row.maamarId];
                        const secLbl = sectionTitleUi(
                          uiLang,
                          row.sectionId,
                          te?.section_title_he ?? row.sectionTitleHe,
                        );
                        const yrLbl = yearDisplayUi(uiLang, row.yearHe, row.yearNum);
                        return (
                          <article
                            key={row.maamarId}
                            className={`matrix-year-col is-${row.eraBand}`}
                            data-matrix-col={row.maamarId}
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
