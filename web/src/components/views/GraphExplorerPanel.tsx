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
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { TocEntry, UiLang } from "../../types/corpus.ts";

export interface SciteIntentTally {
  readonly intentKey: string;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly count: number;
}

export interface SciteReverseSourceItem {
  readonly sourceRef: string;
  readonly displayHe: string;
  readonly totalCitations: number;
  readonly tallies: readonly SciteIntentTally[];
  readonly angleGroups: readonly {
    readonly angleId: string;
    readonly angleLabelHe: string;
    readonly occurrences: readonly {
      readonly maamarId: string;
      readonly segIndex: number;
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
  readonly q: string;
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
          {sciteItems.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            sciteItems.slice(0, 40).map((item) => (
              <div key={item.sourceRef} className="index-card">
                <div className="scite-card-head" dir={dir}>
                  <h3 dir="rtl">{item.displayHe}</h3>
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
                    {entry.header_he} ({entry.year_he ?? ""})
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
                    {entry.header_he} ({entry.year_he ?? ""})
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
                    {maamarStops.length >= 2 && (
                      <button
                        type="button"
                        className="kinyan-reveal-btn"
                        dir={dir}
                        onClick={() => {
                          actions.startGraphTrail?.({
                            titleHe: `${tocById[effectiveFrom]?.header_he ?? effectiveFrom} -> ${tocById[effectiveTo]?.header_he ?? effectiveTo}`,
                            stops: maamarStops,
                            currentIndex: 0,
                          });
                        }}
                      >
                        {dict.graphStartTrailBtn}
                      </button>
                    )}
                  </div>

                  <div className="bridge-hops-flow" dir="rtl">
                    {route.hops.map((hop, hIdx) => (
                      <div key={`${route.pathId}-${hop.nodeId}-${String(hIdx)}`} className="bridge-hop-cell">
                        {hIdx > 0 && (
                          <span className="bridge-hop-arrow" aria-hidden="true">
                            {"<-"}
                          </span>
                        )}
                        <div className="triad-tier-box" dir="rtl">
                          <div className="chip-meta-en">{hop.kindLabelHe}</div>
                          <strong>{hop.labelHe}</strong>
                          {hop.edgeToNextHe !== undefined && hop.edgeToNextHe !== "" && (
                            <div className="text-muted-sm">{hop.edgeToNextHe}</div>
                          )}
                        </div>
                      </div>
                    ))}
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
