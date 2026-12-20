import { memo, useCallback, type KeyboardEvent, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { UiLang } from "../../types/corpus.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { CloseIcon, ExternalLinkIcon } from "../common/Icons.tsx";

export interface CompassNodeItem {
  readonly id: string;
  readonly labelHe: string;
  readonly subLabelHe?: string;
  readonly edgeKind: "verified" | "inferred";
  readonly internalHref?: string;
  readonly externalUrl?: string;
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
}

export const CompassEgoGraph = memo(function CompassEgoGraph({
  isOpen,
  centerTitleHe,
  centerSubHe,
  quadrants,
  uiLang,
  onClose,
}: CompassEgoGraphProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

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

  if (!isOpen) return null;

  const trailCandidates = [
    ...quadrants.rightPredecessors,
    ...quadrants.leftEvolutions,
    ...quadrants.bottomConcepts,
  ].filter(
    (n): n is CompassNodeItem & { readonly targetMaamarId: string } =>
      n.targetMaamarId !== undefined && n.targetMaamarId !== "",
  );

  const handleLaunchTrail = (): void => {
    if (trailCandidates.length === 0) return;
    const seen = new Set<string>();
    const stops = [];
    for (const c of trailCandidates) {
      if (seen.has(c.targetMaamarId)) continue;
      seen.add(c.targetMaamarId);
      stops.push({
        maamarId: c.targetMaamarId,
        segIndex: c.targetSegIndex ?? null,
        labelHe: c.labelHe,
        ...(c.subLabelHe !== undefined ? { edgeLabelHe: c.subLabelHe } : {}),
      });
      if (stops.length >= 6) break;
    }
    if (stops.length === 0) return;
    actions.startGraphTrail?.({
      titleHe: centerTitleHe,
      stops,
      currentIndex: 0,
    });
  };

  const renderQuadList = (items: readonly CompassNodeItem[]): ReactNode => {
    if (items.length === 0) {
      return (
        <div className="compass-empty-hint" dir={dir}>
          {dict.compassEmptyQuad}
        </div>
      );
    }
    return (
      <div className="compass-node-list">
        {items.slice(0, 6).map((item) => {
          const extUrl = safeHttpUrl(item.externalUrl);
          const cls = `compass-node-chip ${item.edgeKind === "inferred" ? "is-inferred" : "is-verified"}`;
          if (item.internalHref !== undefined && item.internalHref !== "") {
            return (
              <a
                key={item.id}
                role="treeitem"
                aria-selected={false}
                className={cls}
                href={item.internalHref}
                dir="rtl"
              >
                <span className="compass-node-main">{item.labelHe}</span>
                {item.subLabelHe !== undefined && item.subLabelHe !== "" && (
                  <span className="compass-node-sub">{item.subLabelHe}</span>
                )}
              </a>
            );
          }
          if (extUrl !== "") {
            return (
              <a
                key={item.id}
                role="treeitem"
                aria-selected={false}
                className={cls}
                href={extUrl}
                target="_blank"
                rel="noopener noreferrer"
                dir="rtl"
              >
                <span className="compass-node-main">
                  {item.labelHe} <ExternalLinkIcon size={11} />
                </span>
                {item.subLabelHe !== undefined && item.subLabelHe !== "" && (
                  <span className="compass-node-sub">{item.subLabelHe}</span>
                )}
              </a>
            );
          }
          return (
            <div
              key={item.id}
              role="treeitem"
              aria-selected={false}
              tabIndex={0}
              className={cls}
              dir="rtl"
            >
              <span className="compass-node-main">{item.labelHe}</span>
              {item.subLabelHe !== undefined && item.subLabelHe !== "" && (
                <span className="compass-node-sub">{item.subLabelHe}</span>
              )}
            </div>
          );
        })}
      </div>
    );
  };

  return (
    <section
      id="compass-ego-graph"
      className="compass-ego-drawer no-print"
      aria-label={dict.compassHeading}
      dir={dir}
    >
      <header className="compass-ego-header" dir={dir}>
        <h3 className="compass-ego-title" dir={dir}>
          {dict.compassHeading}
        </h3>
        <div className="compass-ego-actions">
          {trailCandidates.length > 0 && (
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
            onClick={onClose}
          >
            <CloseIcon size={14} />
          </button>
        </div>
      </header>

      <div
        className="compass-grid"
        role="tree"
        aria-label={dict.compassHeading}
        tabIndex={-1}
        dir="rtl"
        onKeyDown={handleTreeKeyDown}
      >
        <div className="compass-quad compass-quad-top" role="group" aria-label={dict.compassQuadTop}>
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadTop}
          </div>
          {renderQuadList(quadrants.topRoots)}
        </div>

        <div
          className="compass-quad compass-quad-right"
          role="group"
          aria-label={dict.compassQuadRight}
        >
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadRight}
          </div>
          {renderQuadList(quadrants.rightPredecessors)}
        </div>

        <div className="compass-center-hub">
          <svg
            className="compass-spokes-svg"
            viewBox="0 0 180 120"
            aria-hidden="true"
          >
            <line x1="90" y1="6" x2="90" y2="34" stroke="currentColor" strokeWidth="1.5" />
            <line x1="90" y1="86" x2="90" y2="114" stroke="currentColor" strokeWidth="1.5" strokeDasharray="3 2" />
            <line x1="12" y1="60" x2="42" y2="60" stroke="currentColor" strokeWidth="1.5" />
            <line x1="138" y1="60" x2="168" y2="60" stroke="currentColor" strokeWidth="1.5" />
          </svg>
          <div className="compass-center-card" dir="rtl">
            <strong>{centerTitleHe}</strong>
            <span>{centerSubHe}</span>
          </div>
        </div>

        <div
          className="compass-quad compass-quad-left"
          role="group"
          aria-label={dict.compassQuadLeft}
        >
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadLeft}
          </div>
          {renderQuadList(quadrants.leftEvolutions)}
        </div>

        <div
          className="compass-quad compass-quad-bottom"
          role="group"
          aria-label={dict.compassQuadBottom}
        >
          <div className="compass-quad-title" dir={dir}>
            {dict.compassQuadBottom}
          </div>
          {renderQuadList(quadrants.bottomConcepts)}
        </div>
      </div>
    </section>
  );
});
