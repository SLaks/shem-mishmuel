import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import type {
  CompassQuadrant,
  GraphEdgeKind,
  GraphNodeKind,
} from "../../lib/graphQuery.ts";
import { getCompiledTopology } from "../../reader/engineAdapters.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type {
  CompassDirection,
  GraphDocument,
  GraphTrailStop,
  Maamar,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import { ChevronStartIcon, CloseIcon, ExternalLinkIcon } from "../common/Icons.tsx";
import { CompassNodePopup } from "./CompassNodePopup.tsx";

export interface CompassNodeItem {
  readonly id: string;
  readonly labelHe: string;
  readonly subLabelHe?: string;
  readonly edgeKind: "verified" | "inferred";
  readonly quadrant?: CompassQuadrant;
  readonly nodeKind?: GraphNodeKind;
  readonly edgeKindName?: GraphEdgeKind;
  readonly internalHref?: string;
  readonly externalUrl?: string;
  readonly topicPageHref?: string;
  readonly sefariaRef?: string;
  readonly provider?: string;
  readonly isUnavailable?: boolean;
  readonly fragmentHe?: string;
  readonly biurNoteHe?: string;
  readonly matchedCitationId?: string;
  readonly matchedParallelId?: string;
  readonly matchedSelfRefId?: string;
  readonly targetMaamarId?: string;
  readonly targetSegIndex?: number | null;
}

export interface CompassQuadrantsData {
  readonly topRoots: readonly CompassNodeItem[];
  readonly rightPredecessors: readonly CompassNodeItem[];
  readonly leftEvolutions: readonly CompassNodeItem[];
  readonly bottomConcepts: readonly CompassNodeItem[];
}

export interface CompassEgoGraphProps {
  readonly isOpen: boolean;
  readonly centerTitleHe: string;
  readonly centerSubHe: string;
  readonly quadrants: CompassQuadrantsData;
  readonly uiLang: UiLang;
  readonly onClose: () => void;
  readonly currentMaamar?: Maamar | null;
  readonly tocById?: Readonly<Record<string, TocEntry>>;
  readonly graphDoc?: GraphDocument | null;
  readonly topologyDoc?: unknown;
}

interface ComputedEdgeLine {
  readonly key: string;
  readonly nodeId: string;
  readonly quad: CompassQuadrant;
  readonly verified: boolean;
  readonly d: string;
  readonly endX: number;
  readonly endY: number;
  readonly startX: number;
  readonly startY: number;
}

interface OpenPopupState {
  readonly item: CompassNodeItem;
  readonly anchorEl: HTMLElement | null;
  readonly forMaamarId: string;
}

interface GridOverlaySize {
  readonly width: number;
  readonly height: number;
  readonly lines: readonly ComputedEdgeLine[];
}

function buildCurvePath(
  quad: CompassQuadrant,
  cRect: DOMRect,
  nRect: DOMRect,
  gRect: DOMRect,
  portIdx: number,
  portCount: number,
): ComputedEdgeLine | null {
  if (cRect.width === 0 || nRect.width === 0 || nRect.height === 0) return null;
  const frac = portCount <= 1 ? 0.5 : 0.18 + (0.64 * portIdx) / (portCount - 1);

  let sx: number;
  let sy: number;
  let ex: number;
  let ey: number;
  let c1x: number;
  let c1y: number;
  let c2x: number;
  let c2y: number;

  const rel = (x: number, y: number): readonly [number, number] => [
    x - gRect.left,
    y - gRect.top,
  ];

  if (quad === "top") {
    // Route curves cleanly around the left/right edges of the stacked top quadrant
    // except for the bottom-most chip, which drops straight down to the center card.
    const isBottomMost = portIdx === portCount - 1;
    if (isBottomMost) {
      [sx, sy] = rel(nRect.left + nRect.width / 2, nRect.bottom);
      [ex, ey] = rel(cRect.left + cRect.width / 2, cRect.top);
      const midY = (sy + ey) / 2;
      c1x = sx;
      c1y = midY;
      c2x = ex;
      c2y = midY;
    } else {
      const routeRight = portIdx % 2 === 0;
      const laneOffset = 14 + Math.floor(portIdx / 2) * 10;
      const sideX = routeRight ? nRect.right : nRect.left;
      const targetFrac = routeRight ? 0.68 + 0.08 * Math.min(2, portIdx / 2) : 0.32 - 0.08 * Math.min(2, portIdx / 2);
      [sx, sy] = rel(sideX, nRect.top + nRect.height / 2);
      [ex, ey] = rel(cRect.left + cRect.width * targetFrac, cRect.top);
      c1x = sx + (routeRight ? laneOffset + 12 : -(laneOffset + 12));
      c1y = sy;
      c2x = ex + (routeRight ? laneOffset * 0.4 : -laneOffset * 0.4);
      c2y = sy + (ey - sy) * 0.65;
    }
  } else if (quad === "bottom") {
    // Route curves cleanly around the left/right edges of the stacked bottom quadrant
    // except for the top-most chip, which drops straight down from the center card.
    const isTopMost = portIdx === 0;
    if (isTopMost) {
      [sx, sy] = rel(cRect.left + cRect.width / 2, cRect.bottom);
      [ex, ey] = rel(nRect.left + nRect.width / 2, nRect.top);
      const midY = (sy + ey) / 2;
      c1x = sx;
      c1y = midY;
      c2x = ex;
      c2y = midY;
    } else {
      const routeRight = portIdx % 2 === 1;
      const laneOffset = 14 + Math.floor((portIdx - 1) / 2) * 10;
      const sideX = routeRight ? nRect.right : nRect.left;
      const srcFrac = routeRight ? 0.68 + 0.08 * Math.min(2, portIdx / 2) : 0.32 - 0.08 * Math.min(2, portIdx / 2);
      [sx, sy] = rel(cRect.left + cRect.width * srcFrac, cRect.bottom);
      [ex, ey] = rel(sideX, nRect.top + nRect.height / 2);
      c1x = sx + (routeRight ? laneOffset * 0.4 : -laneOffset * 0.4);
      c1y = sx === ex ? sy : sy + (ey - sy) * 0.35;
      c2x = ex + (routeRight ? laneOffset + 12 : -(laneOffset + 12));
      c2y = ey;
    }
  } else if (quad === "right") {
    // RTL reading flow: Right (earlier) -> Center
    const centerOnLeft = cRect.left < nRect.left;
    if (centerOnLeft) {
      [sx, sy] = rel(nRect.left, nRect.top + nRect.height / 2);
      [ex, ey] = rel(cRect.right, cRect.top + cRect.height * frac);
    } else {
      [sx, sy] = rel(nRect.right, nRect.top + nRect.height / 2);
      [ex, ey] = rel(cRect.left, cRect.top + cRect.height * frac);
    }
    const midX = (sx + ex) / 2;
    c1x = midX;
    c1y = sy;
    c2x = midX;
    c2y = ey;
  } else {
    // Left (later): Center -> Left
    const targetOnLeft = nRect.left < cRect.left;
    if (targetOnLeft) {
      [sx, sy] = rel(cRect.left, cRect.top + cRect.height * frac);
      [ex, ey] = rel(nRect.right, nRect.top + nRect.height / 2);
    } else {
      [sx, sy] = rel(cRect.right, cRect.top + cRect.height * frac);
      [ex, ey] = rel(nRect.left, nRect.top + nRect.height / 2);
    }
    const midX = (sx + ex) / 2;
    c1x = midX;
    c1y = sy;
    c2x = midX;
    c2y = ey;
  }

  return {
    key: `${quad}-${String(portIdx)}`,
    nodeId: "",
    quad,
    verified: true,
    startX: Number(sx.toFixed(1)),
    startY: Number(sy.toFixed(1)),
    endX: Number(ex.toFixed(1)),
    endY: Number(ey.toFixed(1)),
    d: `M ${sx.toFixed(1)} ${sy.toFixed(1)} C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${ex.toFixed(1)} ${ey.toFixed(1)}`,
  };
}

export const CompassEgoGraph = memo(function CompassEgoGraph({
  isOpen,
  centerTitleHe,
  centerSubHe,
  quadrants,
  uiLang,
  onClose,
  currentMaamar = null,
  tocById = {},
  graphDoc = null,
  topologyDoc = null,
}: CompassEgoGraphProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();
  const transitionSeq = useAppSelector((s) => s.compassTransitionSeq);
  const transitionDir = useAppSelector((s) => s.compassTransitionDir);
  const compassHistory = useAppSelector((s) => s.compassHistory);

  const [containerEl, setContainerEl] = useState<HTMLElement | null>(null);
  const gridRef = useRef<HTMLDivElement | null>(null);
  const centerCardRef = useRef<HTMLButtonElement | null>(null);

  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  const [expandedQuads, setExpandedQuads] = useState<ReadonlySet<CompassQuadrant>>(() => new Set());
  const [openPopup, setOpenPopup] = useState<OpenPopupState | null>(null);
  const [overlay, setOverlay] = useState<GridOverlaySize>({ width: 0, height: 0, lines: [] });

  const activeMaamarId = currentMaamar?.maamar_id ?? "";
  // Derive active popup cleanly during render so switching maamar dismisses stale popup automatically
  const activePopup =
    openPopup !== null && openPopup.forMaamarId === activeMaamarId ? openPopup : null;

  const compiledTopology = useMemo(
    () => getCompiledTopology(topologyDoc),
    [topologyDoc],
  );

  const handleClosePopup = useCallback((): void => {
    setOpenPopup(null);
  }, []);

  const handleNavigateViaCompass = useCallback(
    (maamarId: string, direction: CompassDirection, segIndex?: number | null): void => {
      setOpenPopup(null);
      actions.navigateViaCompass?.(maamarId, {
        direction,
        seg: segIndex ?? null,
      });
    },
    [actions],
  );

  const handleTreeKeyDown = useCallback((e: KeyboardEvent<HTMLDivElement>): void => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = Array.from(
      e.currentTarget.querySelectorAll<HTMLElement>('[role="treeitem"]'),
    );
    if (items.length < 2) return;
    const cur = items.findIndex((el) => el === document.activeElement);
    if (cur < 0) return;
    e.preventDefault();
    const delta = e.key === "ArrowDown" ? 1 : -1;
    const next = items[(cur + delta + items.length) % items.length];
    next?.focus();
  }, []);

  // Measure center card and all node chips to draw smooth Bezier connection curves
  const recomputeEdges = useCallback((): void => {
    const grid = gridRef.current;
    const center = centerCardRef.current;
    if (grid === null || center === null) return;
    const gRect = grid.getBoundingClientRect();
    if (gRect.width < 100 || gRect.height < 60) return;

    // On narrow stacked mobile layout skip cross-grid SVG curves
    if (window.matchMedia("(max-width: 820px)").matches) {
      setOverlay({ width: gRect.width, height: gRect.height, lines: [] });
      return;
    }

    const cRect = center.getBoundingClientRect();
    const quads: readonly { readonly quad: CompassQuadrant; readonly items: readonly CompassNodeItem[] }[] = [
      { quad: "top", items: quadrants.topRoots.slice(0, expandedQuads.has("top") ? 8 : 5) },
      { quad: "right", items: quadrants.rightPredecessors.slice(0, expandedQuads.has("right") ? 8 : 5) },
      { quad: "left", items: quadrants.leftEvolutions.slice(0, expandedQuads.has("left") ? 8 : 5) },
      { quad: "bottom", items: quadrants.bottomConcepts.slice(0, expandedQuads.has("bottom") ? 8 : 5) },
    ];

    const lines: ComputedEdgeLine[] = [];
    for (const { quad, items } of quads) {
      const chipEls = Array.from(
        grid.querySelectorAll<HTMLElement>(`.compass-quad-${quad} [data-compass-node-id]`),
      );
      chipEls.forEach((chip, idx) => {
        const nid = chip.dataset["compassNodeId"] ?? "";
        const item = items.find((x) => x.id === nid) ?? items[idx];
        const curve = buildCurvePath(
          quad,
          cRect,
          chip.getBoundingClientRect(),
          gRect,
          idx,
          chipEls.length,
        );
        if (curve !== null) {
          lines.push({
            ...curve,
            key: `${quad}:${nid}:${String(idx)}`,
            nodeId: nid,
            verified: (item?.edgeKind ?? "verified") === "verified",
          });
        }
      });
    }
    setOverlay({ width: gRect.width, height: gRect.height, lines });
  }, [quadrants, expandedQuads]);

  useLayoutEffect(() => {
    if (!isOpen) return;
    recomputeEdges();
    const raf = requestAnimationFrame(recomputeEdges);
    return () => {
      cancelAnimationFrame(raf);
    };
  }, [isOpen, centerTitleHe, transitionSeq, recomputeEdges]);

  useEffect(() => {
    if (!isOpen || transitionSeq === 0) return;
    const raf = requestAnimationFrame(() => {
      centerCardRef.current?.focus({ preventScroll: true });
    });
    return () => {
      cancelAnimationFrame(raf);
    };
  }, [isOpen, transitionSeq]);

  useEffect(() => {
    if (!isOpen) return;
    const grid = gridRef.current;
    if (grid === null) return;
    const ro = new ResizeObserver(() => {
      recomputeEdges();
    });
    ro.observe(grid);
    window.addEventListener("resize", recomputeEdges);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", recomputeEdges);
    };
  }, [isOpen, recomputeEdges]);

  if (!isOpen) return null;

  const seenTrailIds = new Set<string>();
  const trailStops: GraphTrailStop[] = [];
  for (const c of [
    ...quadrants.rightPredecessors,
    ...quadrants.leftEvolutions,
    ...quadrants.bottomConcepts,
  ]) {
    if (c.targetMaamarId === undefined || c.targetMaamarId === "") continue;
    if (seenTrailIds.has(c.targetMaamarId)) continue;
    seenTrailIds.add(c.targetMaamarId);
    trailStops.push({
      maamarId: c.targetMaamarId,
      segIndex: c.targetSegIndex ?? null,
      labelHe: c.labelHe,
      ...(c.subLabelHe !== undefined ? { edgeLabelHe: c.subLabelHe } : {}),
    });
    if (trailStops.length >= 6) break;
  }

  const handleLaunchTrail = (): void => {
    if (trailStops.length < 2) return;
    actions.startGraphTrail?.({
      titleHe: centerTitleHe,
      stops: trailStops,
      currentIndex: 0,
    });
  };

  const prevHistory = compassHistory[compassHistory.length - 1];
  const animKey = `${activeMaamarId}:${String(transitionSeq)}`;
  const animClass =
    transitionSeq > 0 ? `is-transitioning is-anim-${transitionDir}` : "";

  const renderQuadList = (
    quad: CompassQuadrant,
    items: readonly CompassNodeItem[],
  ): ReactNode => {
    if (items.length === 0) {
      return (
        <div className="compass-empty-hint" dir={dir}>
          {dict.compassEmptyQuad}
        </div>
      );
    }
    const isExpandedQuad = expandedQuads.has(quad);
    const visibleItems = items.slice(0, isExpandedQuad ? 8 : 5);
    const hiddenCount = Math.max(0, Math.min(8, items.length) - visibleItems.length);
    return (
      <div className="compass-node-list">
        {visibleItems.map((item) => {
          const isSelected = activePopup?.item.id === item.id;
          const isHovered = hoveredNodeId === item.id;
          const cls = `compass-node-chip quad-${quad} ${item.edgeKind === "inferred" ? "is-inferred" : "is-verified"}${isSelected ? " is-selected" : ""}${isHovered ? " is-hovered" : ""}`;

          const commonHover = {
            onMouseEnter: (): void => {
              setHoveredNodeId(item.id);
            },
            onMouseLeave: (): void => {
              setHoveredNodeId((prev) => (prev === item.id ? null : prev));
            },
            onFocus: (): void => {
              setHoveredNodeId(item.id);
            },
            onBlur: (): void => {
              setHoveredNodeId((prev) => (prev === item.id ? null : prev));
            },
          };

          // Bottom quadrant: topic/kushya/mashal/halacha/motif/angle -> graph-backed topic page
          if (quad === "bottom" && item.topicPageHref !== undefined && item.topicPageHref !== "") {
            return (
              <a
                key={item.id}
                role="treeitem"
                aria-selected={false}
                data-compass-node-id={item.id}
                className={cls}
                href={item.topicPageHref}
                dir="rtl"
                {...commonHover}
              >
                <span className="compass-node-main">{item.labelHe}</span>
                {item.subLabelHe !== undefined && item.subLabelHe !== "" && (
                  <span className="compass-node-sub">{item.subLabelHe}</span>
                )}
              </a>
            );
          }

          // Top, Right, Left (and any bottom Maamar): open citation-like popup with fragment & source link
          const normalizedItem: CompassNodeItem =
            item.quadrant !== undefined ? item : { ...item, quadrant: quad };
          const hasExtBadge =
            item.nodeKind === "CanonicalSource" &&
            item.externalUrl !== undefined &&
            item.externalUrl !== "";

          return (
            <button
              key={item.id}
              type="button"
              role="treeitem"
              aria-selected={isSelected}
              aria-haspopup="dialog"
              aria-expanded={isSelected}
              data-compass-node-id={item.id}
              className={cls}
              dir="rtl"
              onClick={(e) => {
                const el = e.currentTarget;
                setOpenPopup((prev) =>
                  prev !== null &&
                  prev.item.id === normalizedItem.id &&
                  prev.forMaamarId === activeMaamarId
                    ? null
                    : { item: normalizedItem, anchorEl: el, forMaamarId: activeMaamarId },
                );
              }}
              {...commonHover}
            >
              <span className="compass-node-main">
                {item.labelHe} {hasExtBadge ? <ExternalLinkIcon size={10} /> : null}
              </span>
              {item.subLabelHe !== undefined && item.subLabelHe !== "" && (
                <span className="compass-node-sub">{item.subLabelHe}</span>
              )}
            </button>
          );
        })}
        {hiddenCount > 0 && (
          <button
            type="button"
            className="subtle-btn compass-more-btn"
            data-compass-more={quad}
            dir={dir}
            onClick={() => {
              setExpandedQuads((prev) => {
                const next = new Set(prev);
                next.add(quad);
                return next;
              });
            }}
          >
            {uiLang === "en" ? `+${String(hiddenCount)} more` : `+${String(hiddenCount)} עוד`}
          </button>
        )}
      </div>
    );
  };

  return (
    <section
      ref={setContainerEl}
      id="compass-ego-graph"
      className={`compass-ego-drawer no-print ${animClass}`.trim()}
      aria-label={dict.compassHeading}
      data-center-maamar-id={activeMaamarId}
      data-transition-dir={transitionDir}
      data-transition-seq={transitionSeq}
      dir={dir}
    >
      <header className="compass-ego-header" dir={dir}>
        <div className="compass-ego-title-group" dir={dir}>
          <h3 className="compass-ego-title" dir={dir}>
            {dict.compassHeading}
          </h3>
          {prevHistory !== undefined && (
            <button
              type="button"
              className="subtle-btn compass-back-btn"
              dir={dir}
              onClick={() => {
                setOpenPopup(null);
                actions.stepCompassBack?.();
              }}
            >
              <ChevronStartIcon size={13} className="icon-directional" />
              <span>{dict.compassBackBtn}:</span>
              <bdi dir="rtl" className="compass-back-label">
                {prevHistory.titleHe}
              </bdi>
            </button>
          )}
        </div>
        <div className="compass-ego-actions">
          {trailStops.length >= 2 && (
            <button
              type="button"
              className="subtle-btn"
              dir={dir}
              onClick={handleLaunchTrail}
            >
              {dict.compassStartTrail}
            </button>
          )}
          <button
            type="button"
            className="seg-tool-btn"
            aria-label={dict.closeAria}
            title={dict.closeAria}
            onClick={() => {
              setOpenPopup(null);
              onClose();
            }}
          >
            <CloseIcon size={14} />
          </button>
        </div>
      </header>

      <div
        key={animKey}
        ref={gridRef}
        className={`compass-grid ${animClass}`.trim()}
        role="tree"
        aria-label={dict.compassHeading}
        tabIndex={-1}
        dir="rtl"
        onKeyDown={handleTreeKeyDown}
      >
        {overlay.lines.length > 0 && overlay.width > 0 && overlay.height > 0 && (
          <svg
            className="compass-edges-svg"
            width={overlay.width}
            height={overlay.height}
            viewBox={`0 0 ${String(overlay.width)} ${String(overlay.height)}`}
            aria-hidden="true"
          >
            <defs>
              <marker
                id="compass-arrow-top"
                viewBox="0 0 8 8"
                refX="7"
                refY="4"
                markerWidth="5.5"
                markerHeight="5.5"
                orient="auto"
              >
                <path d="M0,1 L7,4 L0,7 z" className="compass-arrow-fill quad-top" />
              </marker>
              <marker
                id="compass-arrow-right"
                viewBox="0 0 8 8"
                refX="7"
                refY="4"
                markerWidth="5.5"
                markerHeight="5.5"
                orient="auto"
              >
                <path d="M0,1 L7,4 L0,7 z" className="compass-arrow-fill quad-right" />
              </marker>
              <marker
                id="compass-arrow-left"
                viewBox="0 0 8 8"
                refX="7"
                refY="4"
                markerWidth="5.5"
                markerHeight="5.5"
                orient="auto"
              >
                <path d="M0,1 L7,4 L0,7 z" className="compass-arrow-fill quad-left" />
              </marker>
              <marker
                id="compass-arrow-bottom"
                viewBox="0 0 8 8"
                refX="7"
                refY="4"
                markerWidth="5.5"
                markerHeight="5.5"
                orient="auto"
              >
                <path d="M0,1 L7,4 L0,7 z" className="compass-arrow-fill quad-bottom" />
              </marker>
            </defs>

            {overlay.lines.map((line) => {
              const isActive =
                hoveredNodeId === line.nodeId || activePopup?.item.id === line.nodeId;
              const hasActiveFocus =
                hoveredNodeId !== null || activePopup !== null;
              const cls = [
                "compass-edge-path",
                `quad-${line.quad}`,
                line.verified ? "is-verified" : "is-inferred",
                isActive ? "is-highlighted" : "",
                hasActiveFocus && !isActive ? "is-dimmed" : "",
              ]
                .filter(Boolean)
                .join(" ");
              return (
                <g key={line.key} className="compass-edge-group">
                  <path
                    d={line.d}
                    className={cls}
                    markerEnd={`url(#compass-arrow-${line.quad})`}
                  />
                  <circle
                    cx={line.startX}
                    cy={line.startY}
                    r={isActive ? 3.2 : 2.2}
                    className={`compass-edge-dot quad-${line.quad}${isActive ? " is-highlighted" : ""}${hasActiveFocus && !isActive ? " is-dimmed" : ""}`}
                  />
                </g>
              );
            })}
          </svg>
        )}

        <div className="compass-quad compass-quad-top" role="group" aria-label={dict.compassQuadTop}>
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadTop}
          </div>
          {renderQuadList("top", quadrants.topRoots)}
        </div>

        <div
          className="compass-quad compass-quad-right"
          role="group"
          aria-label={dict.compassQuadRight}
        >
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadRight}
          </div>
          {renderQuadList("right", quadrants.rightPredecessors)}
        </div>

        <div className="compass-center-hub">
          <button
            ref={centerCardRef}
            type="button"
            className={`compass-center-card ${animClass}`.trim()}
            dir="rtl"
            title={dict.compassJumpCenterHint}
            onClick={() => {
              setOpenPopup(null);
              document
                .querySelector(".maamar-title-banner")
                ?.scrollIntoView({ behavior: "smooth", block: "start" });
            }}
          >
            <strong>{centerTitleHe}</strong>
            <span>{centerSubHe}</span>
          </button>
        </div>

        <div
          className="compass-quad compass-quad-left"
          role="group"
          aria-label={dict.compassQuadLeft}
        >
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadLeft}
          </div>
          {renderQuadList("left", quadrants.leftEvolutions)}
        </div>

        <div
          className="compass-quad compass-quad-bottom"
          role="group"
          aria-label={dict.compassQuadBottom}
        >
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadBottom}
          </div>
          {renderQuadList("bottom", quadrants.bottomConcepts)}
        </div>
      </div>

      {activePopup !== null && currentMaamar !== null && (
        <CompassNodePopup
          item={activePopup.item}
          anchorEl={activePopup.anchorEl}
          containerEl={containerEl}
          currentMaamar={currentMaamar}
          tocById={tocById}
          compiledTopology={compiledTopology}
          graphDoc={graphDoc}
          uiLang={uiLang}
          onClose={handleClosePopup}
          onNavigateMaamarViaCompass={handleNavigateViaCompass}
        />
      )}
    </section>
  );
});
