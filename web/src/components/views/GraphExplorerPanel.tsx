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
  graphNodeKindLabel,
  sectionTitleUi,
  formatHebrewYearDisplay,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { isTopicPageNodeId } from "../../lib/graphNodeDetail.ts";
import type {
  ChronologyTier,
  GraphEdgeKind,
  GraphNodeKind,
} from "../../lib/graphQuery.ts";
import { resolveMasterIdForText } from "../../lib/masterLookup.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import {
  openDynastyMasterPopup,
  openEntitySnippetPopup,
} from "../../state/entityPopupStore.ts";
import type { TocEntry, UiLang } from "../../types/corpus.ts";
import { AuthorNameButton } from "../common/AuthorNameButton.tsx";
import {
  handleMaamarChipClick,
  handleSourceChipClick,
} from "../common/chipPopupHandlers.ts";
import { ArrowEndIcon, LiturgyIcon } from "../common/Icons.tsx";
import {
  CHRONOLOGY_TIER_ORDER,
  extractBookPrefix,
  formatSourceTierLabel,
  resolveSourceTierBucket,
  shouldHideSingleMatchedHeader,
  sortItemsByMode,
  useCollapsibleCategories,
  type GroupByOption,
} from "./topicsGroupingHelpers.ts";
import {
  CollapsibleTopicSection,
  ProgressiveBatchList,
  TopicsCategoryFilterBar,
  type CategoryFilterOption,
} from "./topicsSectionPrimitives.tsx";
import { useTopicsViewParams, type TopicsSortMode } from "./topicsUrlState.ts";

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
  readonly nodeKind?: "CanonicalSource" | "Work" | "Maamar" | undefined;
  readonly maamarId?: string | undefined;
  readonly segIndex?: number | undefined;
  readonly sefariaRef?: string | undefined;
  readonly workLabelHe?: string | undefined;
  readonly authorHe?: string | undefined;
  readonly oneLineNoteHe?: string | undefined;
  readonly children: readonly GenealogyTreeNodeView[];
}

export interface ShortestPathBridgeRoute {
  readonly pathId: string;
  readonly totalCost: number;
  readonly hops: readonly {
    readonly nodeId: string;
    readonly nodeKind?: GraphNodeKind | undefined;
    readonly labelHe: string;
    readonly kindLabelHe: string;
    readonly edgeKindName?: GraphEdgeKind | undefined;
    readonly edgeToNextHe?: string | undefined;
    readonly sefariaRef?: string | undefined;
    readonly court?: string | undefined;
    readonly year?: number | undefined;
    readonly tier?: ChronologyTier | undefined;
    readonly maamarId?: string | undefined;
    readonly segIndex?: number | null | undefined;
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
  const sciteParams = useTopicsViewParams("tier", ["tier", "book", "multi_intent"], "s_");
  const genParams = useTopicsViewParams("tier", ["tier"], "g_");
  const [bridgePredicateFilter, setBridgePredicateFilter] = useState<string>("all");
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

  const intentFilteredSciteItems = useMemo(() => {
    return sciteItems.filter((item) => {
      if (sciteLiturgyOnly && item.category !== "liturgy") return false;
      if (sciteIntentFilter !== "all") {
        return item.tallies.some((t) => t.intentKey === sciteIntentFilter && t.count > 0);
      }
      return true;
    });
  }, [sciteIntentFilter, sciteItems, sciteLiturgyOnly]);

  const sciteKeyFor = useCallback(
    (item: SciteReverseSourceItem): string => {
      if (sciteParams.groupBy === "book") return extractBookPrefix(item.sourceRef);
      if (sciteParams.groupBy === "multi_intent") return item.tallies.length >= 2 ? "multi" : "single";
      return String(resolveSourceTierBucket(item.sourceRef, item.displayHe, item.category));
    },
    [sciteParams.groupBy],
  );

  const sciteLabelFor = useCallback(
    (gid: string): string => {
      if (sciteParams.groupBy === "book") return gid;
      if (sciteParams.groupBy === "multi_intent") return dict.topicsMultiIntentLabels[gid] ?? gid;
      return formatSourceTierLabel(Number(gid) as 1 | 2 | 3 | 4 | 5 | 6 | 7, uiLang);
    },
    [dict.topicsMultiIntentLabels, sciteParams.groupBy, uiLang],
  );

  const sciteGroupOrder = useMemo<readonly string[]>(() => {
    if (sciteParams.groupBy === "multi_intent") return ["multi", "single"];
    if (sciteParams.groupBy === "book") {
      const counts = new Map<string, number>();
      for (const item of intentFilteredSciteItems) {
        const k = sciteKeyFor(item);
        counts.set(k, (counts.get(k) ?? 0) + 1);
      }
      return Array.from(counts.entries())
        .sort((a, b) => b[1] - a[1])
        .slice(0, 12)
        .map(([k]) => k);
    }
    return CHRONOLOGY_TIER_ORDER.map(String);
  }, [intentFilteredSciteItems, sciteKeyFor, sciteParams.groupBy]);

  const sciteTierOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const item of intentFilteredSciteItems) {
      const k = sciteKeyFor(item);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    return sciteGroupOrder
      .map((gid) => ({
        id: gid,
        label: sciteLabelFor(gid),
        count: counts.get(gid) ?? 0,
      }))
      .filter((opt) => opt.count > 0 || sciteParams.activeCat === opt.id);
  }, [intentFilteredSciteItems, sciteGroupOrder, sciteKeyFor, sciteLabelFor, sciteParams.activeCat]);

  const groupedSciteItems = useMemo(() => {
    const map = new Map<string, SciteReverseSourceItem[]>();
    for (const item of intentFilteredSciteItems) {
      const k = sciteKeyFor(item);
      if (sciteParams.activeCat !== null && k !== sciteParams.activeCat) continue;
      if (!sciteGroupOrder.includes(k)) continue;
      const list = map.get(k) ?? [];
      list.push(item);
      map.set(k, list);
    }
    return sciteGroupOrder
      .map((gid) => ({
        id: gid,
        label: sciteLabelFor(gid),
        items: sortItemsByMode(map.get(gid) ?? [], sciteParams.sortBy, {
          getCount: (it) => it.totalCitations,
          getLabel: (it) => it.displayHe,
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [intentFilteredSciteItems, sciteGroupOrder, sciteKeyFor, sciteLabelFor, sciteParams.activeCat, sciteParams.sortBy]);

  const sciteSectionIds = useMemo(
    () => groupedSciteItems.map((g) => `scite-${sciteParams.groupBy}-${g.id}`),
    [groupedSciteItems, sciteParams.groupBy],
  );
  const sciteCollapse = useCollapsibleCategories(
    sciteSectionIds,
    `graph-scite-${mode}-${sciteParams.groupBy}`,
  );

  const sciteGroupOptions = useMemo<readonly GroupByOption[]>(
    () => [
      { id: "tier", label: dict.topicsGroupLabels["tier"] ?? "Tier" },
      { id: "book", label: dict.topicsGroupLabels["book"] ?? "Book" },
      { id: "multi_intent", label: dict.topicsGroupLabels["multi_intent"] ?? "Intents" },
    ],
    [dict.topicsGroupLabels],
  );

  const sciteSortOptions = useMemo<readonly { readonly id: TopicsSortMode; readonly label: string }[]>(
    () => [
      { id: "default", label: dict.topicsSortDefault },
      { id: "count", label: dict.topicsSortCount },
      { id: "alpha", label: dict.topicsSortAlpha },
    ],
    [dict.topicsSortAlpha, dict.topicsSortCount, dict.topicsSortDefault],
  );

  const activeSciteFilterLabel =
    sciteParams.activeCat !== null
      ? sciteTierOptions.find((o) => o.id === sciteParams.activeCat)?.label ?? null
      : null;

  const genealogyTierOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<number, number>();
    for (const root of genealogyRoots) {
      counts.set(root.tier, (counts.get(root.tier) ?? 0) + 1);
    }
    return CHRONOLOGY_TIER_ORDER.map((tier) => ({
      id: String(tier),
      label: formatSourceTierLabel(tier, uiLang),
      count: counts.get(tier) ?? 0,
    })).filter((opt) => opt.count > 0 || genParams.activeCat === opt.id);
  }, [genParams.activeCat, genealogyRoots, uiLang]);

  const groupedGenealogyRoots = useMemo(() => {
    const map = new Map<number, GenealogyTreeNodeView[]>();
    for (const root of genealogyRoots) {
      if (genParams.activeCat !== null && String(root.tier) !== genParams.activeCat) continue;
      const list = map.get(root.tier) ?? [];
      list.push(root);
      map.set(root.tier, list);
    }
    return CHRONOLOGY_TIER_ORDER.map((tier) => ({
      tier,
      label: formatSourceTierLabel(tier, uiLang),
      items: map.get(tier) ?? [],
    })).filter((g) => g.items.length > 0);
  }, [genParams.activeCat, genealogyRoots, uiLang]);

  const activeGenFilterLabel =
    genParams.activeCat !== null
      ? genealogyTierOptions.find((o) => o.id === genParams.activeCat)?.label ?? null
      : null;

  const genealogySectionIds = useMemo(
    () => groupedGenealogyRoots.map((g) => `gen-t${String(g.tier)}`),
    [groupedGenealogyRoots],
  );
  const genealogyCollapse = useCollapsibleCategories(genealogySectionIds, `graph-gen-${mode}`);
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

  const availableBridgePredicates = useMemo(() => {
    const counts = new Map<string, number>();
    for (const route of bridgeRoutes) {
      const seenInRoute = new Set<string>();
      for (const hop of route.hops) {
        if (hop.edgeKindName !== undefined && !seenInRoute.has(hop.edgeKindName)) {
          seenInRoute.add(hop.edgeKindName);
          counts.set(hop.edgeKindName, (counts.get(hop.edgeKindName) ?? 0) + 1);
        }
      }
    }
    return Array.from(counts.entries()).map(([kind, count]) => ({ kind, count }));
  }, [bridgeRoutes]);

  const activeBridgePredicateFilter = useMemo(
    () =>
      bridgePredicateFilter !== "all" &&
      availableBridgePredicates.some((p) => p.kind === bridgePredicateFilter)
        ? bridgePredicateFilter
        : "all",
    [availableBridgePredicates, bridgePredicateFilter],
  );

  const filteredBridgeRoutes = useMemo(() => {
    if (activeBridgePredicateFilter === "all") return bridgeRoutes;
    return bridgeRoutes.filter((route) =>
      route.hops.some((hop) => hop.edgeKindName === activeBridgePredicateFilter),
    );
  }, [activeBridgePredicateFilter, bridgeRoutes]);

  const bridgeSectionIds = useMemo(
    () => filteredBridgeRoutes.map((r) => `bridge-route-${r.pathId}`),
    [filteredBridgeRoutes],
  );
  const bridgeCollapse = useCollapsibleCategories(
    bridgeSectionIds,
    `graph-bridge-${effectiveFrom}-${effectiveTo}`,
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

    if (href !== null && node.maamarId !== undefined) {
      const maamarId = node.maamarId;
      return (
        <div key={node.id} className="genealogy-branch">
          <a
            role="treeitem"
            aria-selected={false}
            className={`genealogy-node-box${node.isGhost ? " is-ghost" : ""}`}
            href={href}
            aria-haspopup="dialog"
            dir="rtl"
            onClick={(e) => {
              handleMaamarChipClick(e, {
                id: `gen-maamar:${node.id}`,
                maamarId,
                labelHe: node.displayHe,
                subLabelHe: `T${String(node.tier)} · ${node.tierLabelHe}`,
                segIndex: node.segIndex,
                href,
              });
            }}
          >
            <span className="genealogy-tier-tag">
              T{node.tier} · {node.tierLabelHe}
            </span>
            <strong>{node.displayHe}</strong>
          </a>
          {node.children.length > 0 && (
            <div className="genealogy-children" role="group">
              {node.children.map(renderGenealogyNode)}
            </div>
          )}
        </div>
      );
    }

    const hasRealRef =
      node.sefariaRef !== undefined &&
      node.sefariaRef !== "" &&
      !node.sefariaRef.startsWith("External:");
    const isAuthorDuplicate =
      node.authorHe !== undefined &&
      node.authorHe.trim() !== "" &&
      node.authorHe.trim() === node.displayHe.trim();

    return (
      <div key={node.id} className="genealogy-branch">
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
          <strong>
            {hasRealRef ? (
              <button
                type="button"
                className="inline-source-chip-btn"
                aria-haspopup="dialog"
                dir="rtl"
                onClick={(e) => {
                  handleSourceChipClick(e, {
                    id: `gen-src:${node.id}`,
                    labelHe: node.displayHe,
                    subLabelHe: node.workLabelHe,
                    authorNameHe: node.authorHe,
                    sefariaRef: node.sefariaRef,
                    biurNoteHe: node.oneLineNoteHe,
                    isUnavailable: node.isGhost,
                  });
                }}
              >
                {node.displayHe}
              </button>
            ) : (
              <AuthorNameButton
                text={node.displayHe}
                matchText={node.workLabelHe ?? node.displayHe}
                kind="Work"
                workLabelHe={node.workLabelHe ?? node.displayHe}
                sefariaRef={node.sefariaRef}
                noteHe={node.oneLineNoteHe}
                uiLang={uiLang}
                dir="rtl"
              />
            )}
          </strong>
          {node.authorHe !== undefined && node.authorHe.trim() !== "" && !isAuthorDuplicate && (
            <span className="genealogy-node-author" dir="rtl">
              ·{" "}
              <AuthorNameButton
                text={node.authorHe}
                kind="Author"
                workLabelHe={node.workLabelHe}
                sefariaRef={node.sefariaRef}
                noteHe={node.oneLineNoteHe}
                uiLang={uiLang}
                dir="rtl"
              />
            </span>
          )}
        </div>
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

          <TopicsCategoryFilterBar
            uiLang={uiLang}
            ariaLabel={dict.sciteFilterByTierAria}
            totalCount={intentFilteredSciteItems.length}
            options={sciteTierOptions}
            activeId={sciteParams.activeCat}
            onSelect={(id) => {
              sciteParams.setActiveCat(id);
              if (id !== null) sciteCollapse.expandSection(`scite-${sciteParams.groupBy}-${id}`);
            }}
            collapseState={sciteCollapse}
            groupOptions={sciteGroupOptions}
            activeGroupId={sciteParams.groupBy}
            onSelectGroup={sciteParams.setGroupBy}
            sortOptions={sciteSortOptions}
            activeSort={sciteParams.sortBy}
            onSelectSort={sciteParams.setSortBy}
            density={sciteParams.density}
            onSelectDensity={sciteParams.setDensity}
            jumpSections={groupedSciteItems.map((g) => ({
              id: `scite-${sciteParams.groupBy}-${g.id}`,
              label: g.label,
              count: g.items.length,
            }))}
            hasExtraActiveFilter={sciteIntentFilter !== "all" || sciteLiturgyOnly}
            onClearAll={() => {
              setSciteIntentFilter("all");
              setSciteLiturgyOnly(false);
            }}
            dataTestId="graph-scite"
          />

          {groupedSciteItems.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            <div className={`graph-grouped-sections${sciteParams.density === "compact" ? " is-compact" : ""}`}>
              {groupedSciteItems.map((group, gIdx) => {
                const secId = `scite-${sciteParams.groupBy}-${group.id}`;
                const hideHeader = shouldHideSingleMatchedHeader(
                  groupedSciteItems.length,
                  activeSciteFilterLabel,
                  group.label,
                );
                return (
                  <CollapsibleTopicSection
                    key={secId}
                    id={secId}
                    heading={group.label}
                    count={group.items.length}
                    hideHeader={hideHeader}
                    headingTag="h4"
                    dir={dir}
                    collapsed={sciteCollapse.collapsedSections.has(secId)}
                    onToggle={sciteCollapse.toggleSection}
                    marginTop={gIdx > 0 ? "1.1rem" : undefined}
                  >
                    <ProgressiveBatchList
                      key={`${sciteIntentFilter}\0${String(sciteLiturgyOnly)}\0${secId}`}
                      items={group.items}
                      uiLang={uiLang}
                      initialCount={24}
                      stepCount={40}
                      renderItem={(item) => (
                        <div
                          key={item.sourceRef}
                          className={`index-card${sciteParams.density === "compact" ? " is-compact" : ""}`}
                        >
                          <div className="scite-card-head" dir={dir}>
                            <div style={{ display: "inline-flex", alignItems: "center", gap: "6px", flexWrap: "wrap" }}>
                              <button
                                type="button"
                                className="scite-source-chip-btn"
                                aria-haspopup="dialog"
                                dir="rtl"
                                onClick={(e) => {
                                  handleSourceChipClick(e, {
                                    id: `scite-src:${item.sourceRef}`,
                                    labelHe: item.displayHe,
                                    sefariaRef: item.sourceRef,
                                    topicPageHref:
                                      actions.buildTopicNodeUrl?.(
                                        `source:${item.sourceRef}`,
                                      ) ??
                                      `/topics/node?id=${encodeURIComponent(`source:${item.sourceRef}`)}`,
                                  });
                                }}
                              >
                                {item.displayHe}
                              </button>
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
                                  const chipMeta = `${secLbl} · ${yrLbl} · ${occ.intentLabelHe}`;
                                  const chipLabel = te?.header_he ?? occ.maamarId;
                                  return (
                                    <a
                                      key={`${occ.maamarId}-${String(occ.segIndex)}-${String(idx)}`}
                                      className="locus-chip"
                                      href={href}
                                      aria-haspopup="dialog"
                                      onClick={(e) => {
                                        handleMaamarChipClick(e, {
                                          id: `scite-occ:${item.sourceRef}:${occ.maamarId}:${String(occ.segIndex)}`,
                                          maamarId: occ.maamarId,
                                          labelHe: chipLabel,
                                          subLabelHe: chipMeta,
                                          segIndex: occ.segIndex,
                                          href,
                                        });
                                      }}
                                    >
                                      <div className="chip-meta-en" dir={dir}>
                                        {chipMeta}
                                      </div>
                                      <div dir="rtl">{chipLabel}</div>
                                    </a>
                                  );
                                })}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    />
                  </CollapsibleTopicSection>
                );
              })}
            </div>
          )}
        </div>
      )}

      {mode === "genealogy" && (
        <>
          <TopicsCategoryFilterBar
            uiLang={uiLang}
            ariaLabel={dict.genealogyFilterByTierAria}
            totalCount={genealogyRoots.length}
            options={genealogyTierOptions}
            activeId={genParams.activeCat}
            onSelect={(id) => {
              genParams.setActiveCat(id);
              if (id !== null) genealogyCollapse.expandSection(`gen-t${id}`);
            }}
            collapseState={genealogyCollapse}
            jumpSections={groupedGenealogyRoots.map((g) => ({
              id: `gen-t${String(g.tier)}`,
              label: g.label,
              count: g.items.length,
            }))}
            dataTestId="graph-genealogy"
          />
          <div
            className="genealogy-tree-groups"
            role="region"
            aria-label={dict.graphModeGenealogy}
            dir="rtl"
          >
            {groupedGenealogyRoots.length === 0 ? (
              <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
                {dict.noTopicsFound}
              </p>
            ) : (
              groupedGenealogyRoots.map((group, gIdx) => {
                const secId = `gen-t${String(group.tier)}`;
                const hideHeader = shouldHideSingleMatchedHeader(
                  groupedGenealogyRoots.length,
                  activeGenFilterLabel,
                  group.label,
                );
                return (
                  <CollapsibleTopicSection
                    key={secId}
                    id={secId}
                    heading={group.label}
                    count={group.items.length}
                    hideHeader={hideHeader}
                    headingTag="h4"
                    dir={dir}
                    collapsed={genealogyCollapse.collapsedSections.has(secId)}
                    onToggle={genealogyCollapse.toggleSection}
                    marginTop={gIdx > 0 ? "0.95rem" : undefined}
                  >
                    <div
                      className="genealogy-tree-root"
                      role="tree"
                      aria-label={`${dict.graphModeGenealogy} — ${group.label}`}
                      tabIndex={-1}
                      dir="rtl"
                      onKeyDown={handleTreeKeyDown}
                    >
                      {group.items.slice(0, 25).map(renderGenealogyNode)}
                    </div>
                  </CollapsibleTopicSection>
                );
              })
            )}
          </div>
        </>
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

          {availableBridgePredicates.length > 1 && (
            <div
              className="bridge-predicate-filters"
              role="group"
              aria-label={dict.graphPredicateFilterAll}
              dir={dir}
              style={{
                display: "flex",
                flexWrap: "wrap",
                gap: "0.4rem",
                marginTop: "0.65rem",
              }}
            >
              <button
                type="button"
                className={`pill-filter${activeBridgePredicateFilter === "all" ? " active" : ""}`}
                aria-pressed={activeBridgePredicateFilter === "all"}
                onClick={() => {
                  setBridgePredicateFilter("all");
                }}
              >
                {dict.graphPredicateFilterAll} ({String(bridgeRoutes.length)})
              </button>
              {availableBridgePredicates.map((pred) => (
                <button
                  key={pred.kind}
                  type="button"
                  className={`pill-filter${activeBridgePredicateFilter === pred.kind ? " active" : ""}`}
                  aria-pressed={activeBridgePredicateFilter === pred.kind}
                  onClick={() => {
                    setBridgePredicateFilter(pred.kind);
                  }}
                >
                  {dict.compassPopupEdgeLabel(pred.kind)} ({String(pred.count)})
                </button>
              ))}
            </div>
          )}

          {bridgeCollapse.showCollapseAll && (
            <div style={{ marginTop: "0.65rem", display: "flex", justifyContent: "flex-end" }}>
              <button
                type="button"
                className="subtle-btn topics-collapse-all-btn"
                data-topics-collapse-all="1"
                aria-pressed={bridgeCollapse.areAllCollapsed}
                dir={dir}
                onClick={bridgeCollapse.toggleCollapseAll}
              >
                {bridgeCollapse.areAllCollapsed
                  ? dict.topicsExpandAllBtn
                  : dict.topicsCollapseAllBtn}
              </button>
            </div>
          )}

          {filteredBridgeRoutes.length === 0 ? (
            <p dir={dir} style={{ color: "var(--ink-muted)", marginTop: "0.85rem" }}>
              {dict.graphBridgeNoPath}
            </p>
          ) : (
            filteredBridgeRoutes.map((route, rIdx) => {
              const secId = `bridge-route-${route.pathId}`;
              const maamarStops = route.hops
                .filter(
                  (h): h is (typeof route.hops)[number] & { readonly maamarId: string } =>
                    h.maamarId !== undefined && h.maamarId !== "",
                )
                .map((h) => {
                  const stopEdgeLabel =
                    h.edgeKindName !== undefined
                      ? dict.compassPopupEdgeLabel(h.edgeKindName)
                      : h.edgeToNextHe !== undefined && h.edgeToNextHe !== ""
                        ? h.edgeToNextHe.replace(/_/g, " ")
                        : "";
                  return {
                    maamarId: h.maamarId,
                    segIndex: h.segIndex ?? null,
                    labelHe: h.labelHe,
                    ...(stopEdgeLabel !== "" ? { edgeLabelHe: stopEdgeLabel } : {}),
                  };
                });

              return (
                <CollapsibleTopicSection
                  key={route.pathId}
                  id={secId}
                  heading={dict.bridgeRouteSectionHeading(rIdx + 1, route.totalCost.toFixed(2))}
                  headingTag="h4"
                  dir={dir}
                  collapsed={bridgeCollapse.collapsedSections.has(secId)}
                  onToggle={bridgeCollapse.toggleSection}
                  marginTop={rIdx > 0 ? "0.85rem" : "0.5rem"}
                >
                  <div className="index-card bridge-route-card" style={{ marginBottom: 0 }}>
                    {new Set(maamarStops.map((s) => s.maamarId)).size >= 2 && (
                      <div className="bridge-route-header" dir={dir}>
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
                      </div>
                    )}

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
                        const hopKindLabel =
                          hop.nodeKind !== undefined
                            ? graphNodeKindLabel(dict, hop.nodeKind)
                            : hop.kindLabelHe.replace(/_/g, " ");
                        const edgeLabel =
                          hop.edgeKindName !== undefined
                            ? dict.compassPopupEdgeLabel(hop.edgeKindName)
                            : hop.edgeToNextHe !== undefined && hop.edgeToNextHe !== ""
                              ? hop.edgeToNextHe.replace(/_/g, " ")
                              : "";
                        const maamarHref =
                          hop.maamarId !== undefined && hop.maamarId !== ""
                            ? actions.buildMaamarUrl?.(hop.maamarId, {
                                seg: hop.segIndex ?? null,
                              }) ?? `/maamar/${encodeURIComponent(hop.maamarId)}`
                            : null;
                        const isAuthorWorkOrCourt =
                          hop.nodeKind === "Author" ||
                          hop.nodeKind === "Work" ||
                          hop.nodeKind === "ChassidicCourt";
                        const ghostMasterId =
                          hop.nodeKind === "CanonicalSource" &&
                          (hop.sefariaRef === undefined ||
                            hop.sefariaRef === "" ||
                            hop.sefariaRef.startsWith("External:"))
                            ? resolveMasterIdForText(hop.labelHe)
                            : null;
                        const hopTopicHref = isTopicPageNodeId(hop.nodeId, hop.nodeKind)
                          ? actions.buildTopicNodeUrl?.(hop.nodeId) ??
                            `/topics/node?id=${encodeURIComponent(hop.nodeId)}`
                          : undefined;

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
                                <span className="chip-meta-en">{hopKindLabel}</span>
                              </div>
                              <strong>
                                {maamarHref !== null && hop.maamarId !== undefined ? (
                                  <a
                                    className="inline-source-chip-btn"
                                    href={maamarHref}
                                    aria-haspopup="dialog"
                                    dir="rtl"
                                    onClick={(e) => {
                                      handleMaamarChipClick(e, {
                                        id: `bridge-maamar:${route.pathId}:${hop.nodeId}`,
                                        maamarId: hop.maamarId ?? "",
                                        labelHe: hop.labelHe,
                                        subLabelHe: hopKindLabel,
                                        segIndex: hop.segIndex,
                                        href: maamarHref,
                                      });
                                    }}
                                  >
                                    {hop.labelHe}
                                  </a>
                                ) : isAuthorWorkOrCourt ? (
                                  <AuthorNameButton
                                    text={hop.labelHe}
                                    kind={hop.nodeKind}
                                    nodeId={hop.nodeId}
                                    uiLang={uiLang}
                                    dir="rtl"
                                  />
                                ) : ghostMasterId !== null ? (
                                  <button
                                    type="button"
                                    className="master-name-link"
                                    data-master-id={ghostMasterId}
                                    aria-haspopup="dialog"
                                    dir="rtl"
                                    onClick={(e) => {
                                      openDynastyMasterPopup(ghostMasterId, e.currentTarget);
                                    }}
                                  >
                                    {hop.labelHe}
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    className="inline-source-chip-btn"
                                    aria-haspopup="dialog"
                                    dir="rtl"
                                    onClick={(e) => {
                                      openEntitySnippetPopup(
                                        {
                                          id: `bridge-node:${route.pathId}:${hop.nodeId}`,
                                          labelHe: hop.labelHe,
                                          edgeKind: "verified",
                                          badgeLabel: hopKindLabel,
                                          nodeKind: hop.nodeKind,
                                          sefariaRef: hop.sefariaRef,
                                          topicPageHref: hopTopicHref,
                                        },
                                        e.currentTarget,
                                      );
                                    }}
                                  >
                                    {hop.labelHe}
                                  </button>
                                )}
                              </strong>
                              {edgeLabel !== "" && (
                                <div className="text-muted-sm" dir={dir}>
                                  {edgeLabel}
                                </div>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </CollapsibleTopicSection>
              );
            })
          )}
        </div>
      )}
    </section>
  );
});
