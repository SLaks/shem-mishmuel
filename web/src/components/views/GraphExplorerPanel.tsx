import {
  memo,
  useCallback,
  useMemo,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import {
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  formatHebrewYearDisplay,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { TocEntry, UiLang } from "../../types/corpus.ts";
import { ArrowEndIcon, LiturgyIcon } from "../common/Icons.tsx";

export interface SciteIntentTally {
  readonly intentKey: string;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly count: number;
}

export interface SciteReverseSourceItem {
  readonly sourceRef: string;
  readonly displayHe: string;
  readonly category?: string;
  readonly totalCitations: number;
  readonly tallies: readonly SciteIntentTally[];
  readonly angleGroups: readonly {
    readonly angleId: string;
    readonly angleLabelHe: string;
    readonly occurrences: readonly {
      readonly maamarId: string;
      readonly segIndex: number;
      readonly intentKey?: string;
      readonly intentLabelHe: string;
    }[];
  }[];
}

export interface GenealogyTreeNodeView {
  readonly id: string;
  readonly tier: number;
  readonly tierLabelHe: string;
  readonly displayHe: string;
  readonly isGhost: boolean;
  readonly maamarId?: string;
  readonly segIndex?: number;
  readonly children: readonly GenealogyTreeNodeView[];
}

export interface ShortestPathBridgeRoute {
  readonly pathId: string;
  readonly totalCost: number;
  readonly hops: readonly {
    readonly nodeId: string;
    readonly labelHe: string;
    readonly kindLabelHe: string;
    readonly edgeToNextHe?: string;
    readonly maamarId?: string;
    readonly segIndex?: number | null;
  }[];
}

export interface GraphExplorerPanelProps {
  readonly uiLang: UiLang;
  readonly flatTocList: readonly TocEntry[];
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly sciteItems: readonly SciteReverseSourceItem[];
  readonly genealogyRoots: readonly GenealogyTreeNodeView[];
  readonly computeShortestBridges: (
    fromMaamarId: string,
    toMaamarId: string,
  ) => readonly ShortestPathBridgeRoute[];
}

export const GraphExplorerPanel = memo(function GraphExplorerPanel({
  uiLang,
  flatTocList,
  tocById,
  sciteItems,
  genealogyRoots,
  computeShortestBridges,
}: GraphExplorerPanelProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const [mode, setMode] = useState<"scite" | "genealogy" | "bridge">("scite");
  const [sciteIntentFilter, setSciteIntentFilter] = useState<string>("all");
  const [sciteLiturgyOnly, setSciteLiturgyOnly] = useState(false);
  const [hoveredBridgeNodeId, setHoveredBridgeNodeId] = useState<string | null>(null);
  const [hoveredBridgeEdge, setHoveredBridgeEdge] = useState<{
    readonly routeId: string;
    readonly edgeIdx: number;
  } | null>(null);

  const availableSciteIntents = useMemo(() => {
    const map = new Map<string, { readonly labelHe: string; readonly labelEn: string; count: number }>();
    for (const item of sciteItems) {
      for (const t of item.tallies) {
        const prev = map.get(t.intentKey);
        if (prev !== undefined) {
          prev.count += t.count;
        } else {
          map.set(t.intentKey, {
            labelHe: t.labelHe,
            labelEn: t.labelEn,
            count: t.count,
          });
        }
      }
    }
    return Array.from(map.entries()).map(([key, val]) => ({
      intentKey: key,
      ...val,
    }));
  }, [sciteItems]);

  const hasLiturgySciteItems = useMemo(
    () => sciteItems.some((item) => item.category === "liturgy"),
    [sciteItems],
  );

  const filteredSciteItems = useMemo(() => {
    return sciteItems.filter((item) => {
      if (sciteLiturgyOnly && item.category !== "liturgy") return false;
      if (sciteIntentFilter !== "all") {
        return item.tallies.some((t) => t.intentKey === sciteIntentFilter && t.count > 0);
      }
      return true;
    });
  }, [sciteIntentFilter, sciteItems, sciteLiturgyOnly]);
  const defaultFrom = flatTocList[0]?.maamar_id ?? "";
  const defaultTo =
    flatTocList[Math.min(12, Math.max(0, flatTocList.length - 1))]?.maamar_id ?? "";
  const [fromMid, setFromMid] = useState<string>("");
  const [toMid, setToMid] = useState<string>("");

  const effectiveFrom = fromMid !== "" ? fromMid : defaultFrom;
  const effectiveTo = toMid !== "" ? toMid : defaultTo;

  const bridgeRoutes = useMemo(
    () =>
      mode === "bridge" &&
      effectiveFrom !== "" &&
      effectiveTo !== "" &&
      effectiveFrom !== effectiveTo
        ? computeShortestBridges(effectiveFrom, effectiveTo)
        : [],
    [computeShortestBridges, effectiveFrom, effectiveTo, mode],
  );

  const handleTreeKeyDown = useCallback((e: KeyboardEvent<HTMLDivElement>): void => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = Array.from(
      e.currentTarget.querySelectorAll<HTMLElement>('[role="treeitem"]'),
    );
    if (items.length < 2) return;
    const idx = items.findIndex((el) => el === document.activeElement);
    if (idx < 0) return;
    e.preventDefault();
    const step = e.key === "ArrowDown" ? 1 : -1;
    items[(idx + step + items.length) % items.length]?.focus();
  }, []);

  const renderGenealogyNode = (node: GenealogyTreeNodeView): ReactNode => {
    const href =
      node.maamarId !== undefined && node.maamarId !== ""
        ? actions.buildMaamarUrl?.(node.maamarId, {
            seg: node.segIndex ?? null,
          }) ?? `/maamar/${node.maamarId}`
        : null;

    return (
      <div key={node.id} className="genealogy-branch">
        {href !== null ? (
          <a
            role="treeitem"
            aria-selected={false}
            className={`genealogy-node-box${node.isGhost ? " is-ghost" : ""}`}
            href={href}
            dir="rtl"
          >
            <span className="genealogy-tier-tag">
              T{node.tier} · {node.tierLabelHe}
            </span>
            <strong>{node.displayHe}</strong>
          </a>
        ) : (
          <div
            role="treeitem"
            aria-selected={false}
            tabIndex={0}
            className={`genealogy-node-box${node.isGhost ? " is-ghost" : ""}`}
            dir="rtl"
          >
            <span className="genealogy-tier-tag">
              T{node.tier} · {node.tierLabelHe}
            </span>
            <strong>{node.displayHe}</strong>
          </div>
        )}
        {node.children.length > 0 && (
          <div className="genealogy-children" role="group">
            {node.children.map(renderGenealogyNode)}
          </div>
        )}
      </div>
    );
  };

  return (
    <section className="graph-explorer-panel" dir={dir}>
      <h3 className="graph-section-heading" dir={dir}>
        {dict.graphExplorerHeading}
      </h3>

      <div className="filter-pills" role="tablist" dir={dir}>
        {(
          [
            ["scite", dict.graphModeScite],
            ["genealogy", dict.graphModeGenealogy],
            ["bridge", dict.graphModeBridge],
          ] as const
        ).map(([id, lbl]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={mode === id}
            className={`pill-filter${mode === id ? " active" : ""}`}
            onClick={() => {
              setMode(id);
            }}
          >
            {lbl}
          </button>
        ))}
      </div>

      {mode === "scite" && (
        <div className="scite-explorer-list">
          {(availableSciteIntents.length > 0 || hasLiturgySciteItems) && (
            <div className="scite-intent-filters" dir={dir} data-scite-intent-filters="1">
              <button
                type="button"
                className={`pill-filter${sciteIntentFilter === "all" ? " active" : ""}`}
                aria-pressed={sciteIntentFilter === "all"}
                data-scite-filter="all"
                onClick={() => {
                  setSciteIntentFilter("all");
                }}
              >
                {dict.sciteFilterAll}
              </button>
              {availableSciteIntents.map((intent) => {
                const active = sciteIntentFilter === intent.intentKey;
                return (
                  <button
                    key={intent.intentKey}
                    type="button"
                    className={`pill-filter${active ? " active" : ""}`}
                    aria-pressed={active}
                    data-scite-filter={intent.intentKey}
                    onClick={() => {
                      setSciteIntentFilter(active ? "all" : intent.intentKey);
                    }}
                  >
                    {uiLang === "en" ? intent.labelEn : intent.labelHe} ({intent.count})
                  </button>
                );
              })}
              {hasLiturgySciteItems && (
                <button
                  type="button"
                  className={`pill-filter${sciteLiturgyOnly ? " active" : ""}`}
                  aria-pressed={sciteLiturgyOnly}
                  data-scite-filter="liturgy"
                  onClick={() => {
                    setSciteLiturgyOnly((prev) => !prev);
                  }}
                >
                  <LiturgyIcon size={13} className="liturgy-pill-icon" />
                  {dict.sciteFilterLiturgyOnly}
                </button>
              )}
            </div>
          )}

          {filteredSciteItems.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            filteredSciteItems.slice(0, 40).map((item) => (
              <div key={item.sourceRef} className="index-card">
                <div className="scite-card-head" dir={dir}>
                  <div style={{ display: "inline-flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
                    <h3 dir="rtl">{item.displayHe}</h3>
                    {item.category === "liturgy" && (
                      <span className="category-badge-liturgy" dir={dir}>
                        <LiturgyIcon size={12} />
                        {uiLang === "en" ? dict.liturgyCategoryEn : dict.liturgyCategoryHe}
                      </span>
                    )}
                  </div>
                  <div className="scite-tally-pills" dir={dir}>
                    {item.tallies.map((t) => (
                      <span
                        key={t.intentKey}
                        className={`occ-chip scite-intent-${t.intentKey}`}
                        dir={dir}
                      >
                        {uiLang === "en" ? t.labelEn : t.labelHe}: {t.count}
                      </span>
                    ))}
                  </div>
                </div>

                {item.angleGroups.map((ag) => (
                  <div key={ag.angleId} className="scite-angle-block">
                    {ag.angleLabelHe !== "" && (
                      <div className="scite-angle-title" dir="rtl">
                        {ag.angleLabelHe}
                      </div>
                    )}
                    <div className="locus-chips">
                      {ag.occurrences.map((occ, idx) => {
                        const te = tocById[occ.maamarId];
                        const secLbl =
                          te !== undefined
                            ? sectionTitleUi(
                                uiLang,
                                te.section_id ?? "",
                                te.section_title_he ?? "",
                              )
                            : occ.maamarId;
                        const yrLbl =
                          te !== undefined
                            ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                            : "";
                        const href =
                          actions.buildMaamarUrl?.(occ.maamarId, {
                            seg: occ.segIndex,
                          }) ?? `/maamar/${occ.maamarId}/${String(occ.segIndex)}`;
                        return (
                          <a
                            key={`${occ.maamarId}-${String(occ.segIndex)}-${String(idx)}`}
                            className="locus-chip"
                            href={href}
                          >
                            <div className="chip-meta-en" dir={dir}>
                              {secLbl} · {yrLbl} · {occ.intentLabelHe}
                            </div>
                            <div dir="rtl">{te?.header_he ?? occ.maamarId}</div>
                          </a>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            ))
          )}
        </div>
      )}

      {mode === "genealogy" && (
        <div
          className="genealogy-tree-root"
          role="tree"
          aria-label={dict.graphModeGenealogy}
          tabIndex={-1}
          dir="rtl"
          onKeyDown={handleTreeKeyDown}
        >
          {genealogyRoots.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            genealogyRoots.slice(0, 25).map(renderGenealogyNode)
          )}
        </div>
      )}

      {mode === "bridge" && (
        <div className="bridge-finder-box" dir={dir}>
          <div className="bridge-selectors-row" dir={dir}>
            <label className="bridge-select-field">
              <span>{dict.graphBridgeFromLabel}</span>
              <select
                value={effectiveFrom}
                dir="rtl"
                onChange={(e) => {
                  setFromMid(e.target.value);
                }}
              >
                {flatTocList.map((entry) => (
                  <option key={entry.maamar_id} value={entry.maamar_id}>
                    {entry.header_he} ({formatHebrewYearDisplay(entry.year_he ?? "")})
                  </option>
                ))}
              </select>
            </label>

            <label className="bridge-select-field">
              <span>{dict.graphBridgeToLabel}</span>
              <select
                value={effectiveTo}
                dir="rtl"
                onChange={(e) => {
                  setToMid(e.target.value);
                }}
              >
                {flatTocList.map((entry) => (
                  <option key={entry.maamar_id} value={entry.maamar_id}>
                    {entry.header_he} ({formatHebrewYearDisplay(entry.year_he ?? "")})
                  </option>
                ))}
              </select>
            </label>
          </div>

          {bridgeRoutes.length === 0 ? (
            <p dir={dir} style={{ color: "var(--ink-muted)", marginTop: "0.85rem" }}>
              {dict.graphBridgeNoPath}
            </p>
          ) : (
            bridgeRoutes.map((route, rIdx) => {
              const maamarStops = route.hops
                .filter(
                  (h): h is (typeof route.hops)[number] & { readonly maamarId: string } =>
                    h.maamarId !== undefined && h.maamarId !== "",
                )
                .map((h) => ({
                  maamarId: h.maamarId,
                  segIndex: h.segIndex ?? null,
                  labelHe: h.labelHe,
                  ...(h.edgeToNextHe !== undefined ? { edgeLabelHe: h.edgeToNextHe } : {}),
                }));

              return (
                <div key={route.pathId} className="index-card bridge-route-card">
                  <div className="bridge-route-header" dir={dir}>
                    <strong>
                      #{rIdx + 1} · IDF Cost {route.totalCost.toFixed(2)}
                    </strong>
                    {new Set(maamarStops.map((s) => s.maamarId)).size >= 2 && (
                      <button
                        type="button"
                        className="kinyan-reveal-btn"
                        dir={dir}
                        onClick={() => {
                          actions.startGraphTrail?.({
                            titleHe: `${tocById[effectiveFrom]?.header_he ?? effectiveFrom}${uiLang === "en" ? " → " : " ← "}${tocById[effectiveTo]?.header_he ?? effectiveTo}`,
                            stops: maamarStops,
                            currentIndex: 0,
                          });
                        }}
                      >
                        {dict.graphStartTrailBtn}
                      </button>
                    )}
                  </div>

                  <div className="bridge-hops-flow" dir={dir}>
                    {route.hops.map((hop, hIdx) => {
                      const isNodeLit = hoveredBridgeNodeId === hop.nodeId;
                      const isEdgeLit =
                        hoveredBridgeEdge !== null &&
                        hoveredBridgeEdge.routeId === route.pathId &&
                        hoveredBridgeEdge.edgeIdx === hIdx;
                      const isEdgeEndpoint =
                        hoveredBridgeEdge !== null &&
                        hoveredBridgeEdge.routeId === route.pathId &&
                        (hoveredBridgeEdge.edgeIdx === hIdx ||
                          hoveredBridgeEdge.edgeIdx - 1 === hIdx);
                      return (
                        <div key={`${route.pathId}-${hop.nodeId}-${String(hIdx)}`} className="bridge-hop-cell">
                          {hIdx > 0 && (
                            <span
                              className={`bridge-hop-arrow${isEdgeLit ? " is-edge-highlighted" : ""}`}
                              data-bridge-edge={`${route.pathId}:${String(hIdx)}`}
                              aria-hidden="true"
                              onMouseEnter={() => {
                                setHoveredBridgeEdge({ routeId: route.pathId, edgeIdx: hIdx });
                              }}
                              onMouseLeave={() => {
                                setHoveredBridgeEdge(null);
                              }}
                            >
                              <ArrowEndIcon size={16} />
                            </span>
                          )}
                          <div
                            className={`triad-tier-box bridge-hop-node${isNodeLit ? " is-node-highlighted" : ""}${isEdgeEndpoint ? " is-edge-endpoint" : ""}`}
                            data-bridge-node-id={hop.nodeId}
                            dir="rtl"
                            onMouseEnter={() => {
                              setHoveredBridgeNodeId(hop.nodeId);
                            }}
                            onMouseLeave={() => {
                              setHoveredBridgeNodeId((prev) =>
                                prev === hop.nodeId ? null : prev,
                              );
                            }}
                          >
                            <div className="bridge-hop-meta-row" dir={dir}>
                              <span className="bridge-hop-step-num" dir="ltr">
                                {String(hIdx + 1)}
                              </span>
                              <span className="chip-meta-en">{hop.kindLabelHe}</span>
                            </div>
                            <strong>{hop.labelHe}</strong>
                            {hop.edgeToNextHe !== undefined && hop.edgeToNextHe !== "" && (
                              <div className="text-muted-sm">{hop.edgeToNextHe}</div>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}
    </section>
  );
});
