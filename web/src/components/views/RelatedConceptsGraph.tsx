import { memo, useMemo, useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { computeConstellationLayout } from "../../lib/constellationLayout.ts";
import type { GraphNodeRelatedNodeLink } from "../../lib/graphNodeDetail.ts";
import type { GraphNodeKind } from "../../lib/graphQuery.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { UiLang } from "../../types/corpus.ts";

export interface RelatedConceptsGraphProps {
  readonly centerTitleHe: string;
  readonly centerKind: GraphNodeKind;
  readonly centerKindLabel: string;
  readonly relatedNodes: readonly GraphNodeRelatedNodeLink[];
  readonly fromMaamarId: string | null;
  readonly uiLang: UiLang;
  readonly getKindLabel: (kind: GraphNodeKind) => string;
}

const MAX_CONSTELLATION_NODES = 12;

export const RelatedConceptsGraph = memo(function RelatedConceptsGraph({
  centerTitleHe,
  centerKind,
  centerKindLabel,
  relatedNodes,
  fromMaamarId,
  uiLang,
  getKindLabel,
}: RelatedConceptsGraphProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const [viewMode, setViewMode] = useState<"graph" | "list">("graph");
  const [activeKindFilter, setActiveKindFilter] = useState<GraphNodeKind | "all">("all");
  const [pointerNodeId, setPointerNodeId] = useState<string | null>(null);
  const [focusedNodeId, setFocusedNodeId] = useState<string | null>(null);
  const hoveredNodeId = pointerNodeId ?? focusedNodeId;

  const kindCounts = useMemo(() => {
    const map = new Map<GraphNodeKind, number>();
    for (const rn of relatedNodes) {
      map.set(rn.kind, (map.get(rn.kind) ?? 0) + 1);
    }
    return Array.from(map.entries());
  }, [relatedNodes]);

  const filteredNodes = useMemo(
    () =>
      activeKindFilter === "all"
        ? relatedNodes
        : relatedNodes.filter((n) => n.kind === activeKindFilter),
    [activeKindFilter, relatedNodes],
  );

  const layout = useMemo(
    () => computeConstellationLayout(filteredNodes, MAX_CONSTELLATION_NODES),
    [filteredNodes],
  );

  const hoveredNode = useMemo(
    () =>
      hoveredNodeId !== null
        ? filteredNodes.find((n) => n.nodeId === hoveredNodeId) ?? null
        : null,
    [filteredNodes, hoveredNodeId],
  );

  const hoveredPos = useMemo(
    () =>
      hoveredNodeId !== null
        ? layout.nodes.find((np) => np.node.nodeId === hoveredNodeId) ?? null
        : null,
    [hoveredNodeId, layout.nodes],
  );

  const activePeerVia =
    hoveredNode?.viaLabelHe !== undefined && hoveredNode.viaLabelHe.trim() !== ""
      ? hoveredNode.viaLabelHe
      : null;
  const hasAnyPlottedPeer =
    activePeerVia !== null &&
    layout.nodes.some(
      (np) => np.node.nodeId !== hoveredNodeId && np.node.viaLabelHe === activePeerVia,
    );
  const hasCanvasFocus = hoveredPos !== null || hasAnyPlottedPeer;

  const plottedNodes = useMemo(
    () => layout.nodes.map((np) => np.node),
    [layout.nodes],
  );

  const buildHref = (nodeId: string): string =>
    actions.buildTopicNodeUrl?.(nodeId, fromMaamarId) ??
    `/topics/node?id=${encodeURIComponent(nodeId)}${fromMaamarId !== null && fromMaamarId !== "" ? `&from=${encodeURIComponent(fromMaamarId)}` : ""}`;

  const renderChipGrid = (
    nodes: readonly GraphNodeRelatedNodeLink[],
    inGraph: boolean,
  ): ReactNode => (
    <ul className="graph-node-chip-grid" dir={dir}>
      {nodes.map((rn) => {
        const isActive = hoveredNodeId === rn.nodeId;
        const isPeer =
          activePeerVia !== null && rn.viaLabelHe === activePeerVia && !isActive;
        const hasHover = hoveredNodeId !== null;
        const chipCls = [
          "graph-node-related-chip",
          `kind-${rn.kind.toLowerCase()}`,
          inGraph ? "is-in-graph" : "",
          isActive ? "is-active" : "",
          isPeer ? "is-peer" : "",
          hasHover && !isActive && !isPeer ? "is-dimmed" : "",
        ]
          .filter(Boolean)
          .join(" ");
        return (
          <li key={rn.nodeId}>
            <a
              className={chipCls}
              data-node-id={rn.nodeId}
              data-in-graph={inGraph ? "1" : "0"}
              href={buildHref(rn.nodeId)}
              dir="rtl"
              onMouseEnter={() => {
                setPointerNodeId(rn.nodeId);
              }}
              onMouseLeave={() => {
                setPointerNodeId((prev) => (prev === rn.nodeId ? null : prev));
              }}
              onFocus={() => {
                setFocusedNodeId(rn.nodeId);
              }}
              onBlur={() => {
                setFocusedNodeId((prev) => (prev === rn.nodeId ? null : prev));
              }}
            >
              <span className="graph-node-related-label">{rn.labelHe}</span>
              <span className="graph-node-related-meta" dir={dir}>
                {getKindLabel(rn.kind)}
                {rn.sharedCount > 1 ? ` · ${String(rn.sharedCount)}` : ""}
              </span>
            </a>
          </li>
        );
      })}
    </ul>
  );

  return (
    <section
      className="graph-node-card graph-node-constellation-card"
      dir={dir}
      aria-label={dict.graphNodeConstellationAria}
    >
      <div className="graph-node-constellation-head" dir={dir}>
        <h3 className="graph-node-section-title" dir={dir}>
          {dict.graphNodeRelatedHeading} ({relatedNodes.length})
        </h3>
        {relatedNodes.length > 0 && (
          <div className="graph-node-constellation-controls" dir={dir}>
            {kindCounts.length > 1 && (
              <div
                className="graph-node-kind-pills"
                role="group"
                aria-label={dict.topicsFilterByCategoryAria}
                dir={dir}
              >
                <button
                  type="button"
                  className={`pill-filter${activeKindFilter === "all" ? " active" : ""}`}
                  aria-pressed={activeKindFilter === "all"}
                  onClick={() => {
                    setActiveKindFilter("all");
                    setPointerNodeId(null);
                    setFocusedNodeId(null);
                  }}
                >
                  {dict.graphNodeAllKinds} ({String(relatedNodes.length)})
                </button>
                {kindCounts.map(([k, count]) => (
                  <button
                    key={k}
                    type="button"
                    className={`pill-filter${activeKindFilter === k ? " active" : ""}`}
                    aria-pressed={activeKindFilter === k}
                    onClick={() => {
                      setActiveKindFilter((prev) => (prev === k ? "all" : k));
                      setPointerNodeId(null);
                      setFocusedNodeId(null);
                    }}
                  >
                    {getKindLabel(k)} ({String(count)})
                  </button>
                ))}
              </div>
            )}

            <div
              className="topics-segmented-group graph-node-mode-toggle"
              role="group"
              aria-label={dict.graphNodeConstellationAria}
              dir={dir}
            >
              <button
                type="button"
                className={`topics-segmented-btn${viewMode === "graph" ? " active" : ""}`}
                aria-pressed={viewMode === "graph"}
                onClick={() => {
                  setViewMode("graph");
                }}
              >
                {dict.graphNodeViewGraph}
              </button>
              <button
                type="button"
                className={`topics-segmented-btn${viewMode === "list" ? " active" : ""}`}
                aria-pressed={viewMode === "list"}
                onClick={() => {
                  setViewMode("list");
                }}
              >
                {dict.graphNodeViewList}
              </button>
            </div>
          </div>
        )}
      </div>

      {filteredNodes.length === 0 ? (
        <p className="graph-node-empty" dir={dir}>
          {dict.graphNodeNoRelated}
        </p>
      ) : viewMode === "list" ? (
        renderChipGrid(filteredNodes, false)
      ) : (
        <>
          <div className="constellation-stage" data-constellation-graph="1" dir="ltr">
            <svg
              className="constellation-svg"
              viewBox={`0 0 ${String(layout.width)} ${String(layout.height)}`}
              preserveAspectRatio="xMidYMid meet"
              aria-hidden="true"
            >
              {/* Subtle concentric orbit guides */}
              <ellipse
                cx={layout.centerX}
                cy={layout.centerY}
                rx={255}
                ry={132}
                className="constellation-orbit"
              />
              <ellipse
                cx={layout.centerX}
                cy={layout.centerY}
                rx={378}
                ry={196}
                className="constellation-orbit is-outer"
              />

              {/* Subtle kind sector arcs */}
              {layout.sectors.map((sec) => (
                <path
                  key={sec.kind}
                  d={sec.arcD}
                  className={`constellation-sector-arc kind-${sec.kind.toLowerCase()}`}
                />
              ))}

              {/* Hover-only secondary peer arcs connecting nodes sharing the same discourse */}
              {activePeerVia !== null &&
                layout.peerArcs
                  .filter(
                    (pa) =>
                      pa.viaLabelHe === activePeerVia &&
                      (pa.fromNodeId === hoveredNodeId || pa.toNodeId === hoveredNodeId),
                  )
                  .map((pa) => (
                    <path key={pa.key} d={pa.d} className="constellation-peer-arc" />
                  ))}

              {/* Radial Bezier spokes from center hub to each visible concept */}
              {layout.nodes.map((np) => {
                const isActive = hoveredNodeId === np.node.nodeId;
                const isPeer =
                  activePeerVia !== null &&
                  np.node.viaLabelHe === activePeerVia &&
                  !isActive;
                const cls = [
                  "constellation-spoke",
                  `kind-${np.node.kind.toLowerCase()}`,
                  isActive ? "is-active" : "",
                  isPeer ? "is-peer" : "",
                  hasCanvasFocus && !isActive && !isPeer ? "is-dimmed" : "",
                ]
                  .filter(Boolean)
                  .join(" ");
                return (
                  <path
                    key={np.node.nodeId}
                    d={np.spokeD}
                    strokeWidth={isActive ? np.spokeWidth + 1.1 : np.spokeWidth}
                    className={cls}
                  />
                );
              })}
            </svg>

            {/* Sector labels positioned outside outer ring */}
            {layout.sectors.map((sec) => (
              <span
                key={`lbl-${sec.kind}`}
                className={`constellation-sector-label kind-${sec.kind.toLowerCase()}`}
                style={{
                  left: `${String(sec.leftPct)}%`,
                  top: `${String(sec.topPct)}%`,
                }}
                dir={dir}
              >
                {getKindLabel(sec.kind)} ({String(sec.count)})
              </span>
            ))}

            {/* Center hub node */}
            <div
              className={`constellation-hub kind-${centerKind.toLowerCase()}`}
              style={{ left: "50%", top: "50%" }}
              dir="rtl"
            >
              <span className="constellation-hub-kind" dir={dir}>
                {centerKindLabel}
              </span>
              <strong className="constellation-hub-title">{centerTitleHe}</strong>
            </div>

            {/* Interactive related concept nodes */}
            {layout.nodes.map((np) => {
              const isActive = hoveredNodeId === np.node.nodeId;
              const isPeer =
                activePeerVia !== null &&
                np.node.viaLabelHe === activePeerVia &&
                !isActive;
              const cls = [
                "constellation-node",
                `kind-${np.node.kind.toLowerCase()}`,
                np.ring === 1 ? "is-inner" : "is-outer",
                isActive ? "is-active" : "",
                isPeer ? "is-peer" : "",
                hasCanvasFocus && !isActive && !isPeer ? "is-dimmed" : "",
              ]
                .filter(Boolean)
                .join(" ");
              return (
                <a
                  key={np.node.nodeId}
                  className={cls}
                  data-node-id={np.node.nodeId}
                  href={buildHref(np.node.nodeId)}
                  style={{
                    left: `${String(np.leftPct)}%`,
                    top: `${String(np.topPct)}%`,
                  }}
                  dir="rtl"
                  onMouseEnter={() => {
                    setPointerNodeId(np.node.nodeId);
                  }}
                  onMouseLeave={() => {
                    setPointerNodeId((prev) => (prev === np.node.nodeId ? null : prev));
                  }}
                  onFocus={() => {
                    setFocusedNodeId(np.node.nodeId);
                  }}
                  onBlur={() => {
                    setFocusedNodeId((prev) => (prev === np.node.nodeId ? null : prev));
                  }}
                >
                  <span className="constellation-node-label">{np.node.labelHe}</span>
                  {np.node.sharedCount > 1 && (
                    <span className="constellation-node-weight" dir="ltr">
                      {String(np.node.sharedCount)}
                    </span>
                  )}
                </a>
              );
            })}
          </div>

          {/* Dynamic hover bridge readout */}
          <div className="constellation-status-bar" dir={dir} aria-live="polite">
            {hoveredNode?.viaLabelHe !== undefined && hoveredNode.viaLabelHe !== "" ? (
              <span>
                <bdi dir="rtl"><strong>{hoveredNode.labelHe}</strong></bdi>
                {" · "}
                <bdi dir={dir}>
                  {uiLang === "en" ? "Via discourse: " : "דרך המאמר: "}
                </bdi>
                <bdi dir="rtl">{hoveredNode.viaLabelHe}</bdi>
              </span>
            ) : hoveredNode !== null ? (
              <span>
                <strong dir="rtl">{hoveredNode.labelHe}</strong>
                {" · "}
                {getKindLabel(hoveredNode.kind)}
                {hoveredNode.sharedCount > 1 ? ` · ${String(hoveredNode.sharedCount)}` : ""}
              </span>
            ) : (
              <span>
                {uiLang === "en"
                  ? "Hover a node to trace its bridge discourse; click to open its topic graph page."
                  : "רחפו על צומת להצגת המאמר המקשר; לחצו לפתיחת דף הנושא."}
              </span>
            )}
          </div>

          {/* Synced related concept cards for plotted graph nodes (also serves mobile view) */}
          <div className="constellation-cards" dir={dir}>
            {renderChipGrid(plottedNodes, true)}
          </div>

          {layout.overflowNodes.length > 0 && (
            <div className="constellation-overflow" dir={dir}>
              <div className="graph-node-meta-label" style={{ marginBottom: "0.4rem" }}>
                {dict.graphNodeOverflowLabel(layout.overflowNodes.length)}
              </div>
              {renderChipGrid(layout.overflowNodes, false)}
            </div>
          )}
        </>
      )}
    </section>
  );
});
