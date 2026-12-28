import { useQuery } from "@tanstack/react-query";
import {
  memo,
  useCallback,
  useDeferredValue,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { matchesQuery } from "../../../search-matcher.ts";
import {
  GRAPH_PILLAR_PATHS,
  crossYearMatrixQueryOptions,
  graphPillarQueryOptions,
  graphTopologyQueryOptions,
  hasDataModule,
  kushyaIndexQueryOptions,
  sourcesIndexQueryOptions,
} from "../../data/queries.ts";
import { lookupSourceSnippet } from "../../lib/sourceSnippetLookup.ts";
import {
  buildGenealogyRoots,
  buildSciteExplorerItems,
  filterCrossYearMatrixGroups,
  findShortestBridges,
  type CrossYearGroup,
} from "../../reader/engineAdapters.ts";
import {
  FACET_LABELS_EN,
  FACET_LABELS_HE,
  REL_LABELS,
  SECTION_LABELS_EN,
  authorNameUi,
  courtLabelUi,
  eraLabelUi,
  formatRefUi,
  getUiDir,
  getUiStrings,
  openExternalSourceLabelUi,
  sectionTitleUi,
  seferTitleUi,
  streamLabelUi,
  formatHebrewYearDisplay,
  yearDisplayUi,
  type UiStrings,
} from "../../i18n/strings.ts";
import {
  getAppBridgeActions,
  useAppSelector,
  type AppBridgeActions,
} from "../../state/appBridge.ts";
import type {
  CollectiveMotifsDocument,
  GraphDocument,
  TocEntry,
  TopicFacet,
  TopicItem,
  TopicsDocument,
  TopicSubtab,
  UiLang,
} from "../../types/corpus.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { AuthorNameButton } from "../common/AuthorNameButton.tsx";
import {
  handleMaamarChipClick,
  handleSourceChipClick,
} from "../common/chipPopupHandlers.ts";
import { ArrowEndIcon } from "../common/Icons.tsx";
import { HighlightedExcerpt } from "../common/HighlightedExcerpt.tsx";
import { MasterNameButton } from "../common/MasterNameButton.tsx";
import {
  CrossYearMatrixView,
  type CrossYearGroupView,
} from "./CrossYearMatrixView.tsx";
import { BiureiMusagimSection } from "./BiureiMusagimSection.tsx";
import { DynasticLineageMap } from "./DynasticLineageMap.tsx";
import { GraphExplorerPanel } from "./GraphExplorerPanel.tsx";
import { GraphNodeView } from "./GraphNodeView.tsx";
import {
  AVODAH_SUB_FACET_ORDER,
  CHRONOLOGY_TIER_ORDER,
  HALACHA_WORK_FAMILY_ORDER,
  MASHAL_FAMILY_ORDER,
  buildTopicsSortOptions,
  classifyFrequencyBucket,
  classifyIdfRarityBucket,
  classifyMashalFamily,
  dominantValue,
  extractBookPrefix,
  extractHebrewInitial,
  formatSourceTierLabel,
  inferEraBandId,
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
import { useTopicsViewParams } from "./topicsUrlState.ts";

function mapCrossYearGroupToView(
  group: CrossYearGroup,
  tocById: Readonly<Record<string, TocEntry>>,
): CrossYearGroupView {
  const sharedDisplayByRef = new Map<string, string>();
  for (const sa of group.sharedAnchors) {
    sharedDisplayByRef.set(sa.sefariaRef, sa.displayHe);
  }
  const rows = group.rows.map((row) => {
    const te = tocById[row.maamarId];
    const uniqueList = group.uniqueAnchorsByMaamar[row.maamarId] ?? [];
    const sharedDisplay = row.sharedAnchorRefs
      .map((ref) => sharedDisplayByRef.get(ref) ?? ref)
      .filter(Boolean);
    return {
      maamarId: row.maamarId,
      headerHe: te?.header_he ?? row.titleHe,
      sectionId: row.sectionId,
      sectionTitleHe: te?.section_title_he ?? row.sectionTitleHe,
      yearNum: row.yearNum,
      yearHe: row.yearHe,
      eraBand: row.historicalEra,
      openingCatalystHe: row.openingCatalystHe,
      kushyaHe: row.kushyaHe,
      coreYesodHe: row.coreYesodHe,
      avodahHe: row.avodahHe,
      sharedAnchorsHe: sharedDisplay,
      uniqueAnchorsHe: uniqueList.map((u) => u.displayHe || u.sefariaRef),
    };
  });
  const firstYear = rows[0]?.yearHe ?? "";
  const lastYear = rows[rows.length - 1]?.yearHe ?? "";
  const yearSpanLabelHe =
    firstYear !== "" && lastYear !== "" && firstYear !== lastYear
      ? `${firstYear}–${lastYear}`
      : firstYear;

  return {
    groupId: group.groupId,
    titleHe: group.titleHe,
    ...(group.basis !== undefined ? { basis: group.basis } : {}),
    ...(group.anchorRef !== undefined ? { anchorRef: group.anchorRef } : {}),
    isCalendarBridge: group.isCalendarBridge,
    sectionsInvolved: group.sectionIds,
    yearSpanLabelHe,
    distinctYearCount: group.distinctYearCount,
    rows,
    edges: group.evolutionEdges.map((e, idx) => ({
      id: `${group.groupId}-e-${String(idx)}`,
      fromMaamarId: e.fromMaamarId,
      toMaamarId: e.toMaamarId,
      kind:
        e.kind === "explicit_self_ref"
          ? "self_ref"
          : e.kind === "calendar_bridge"
            ? "calendar_bridge"
            : "cross_year_evolution",
      ...(e.noteHe !== undefined ? { relationLabelHe: e.noteHe } : {}),
      verified: e.verified,
    })),
  };
}

interface SingleQuestionItem {
  readonly key: string;
  readonly kind: "discourse_kushya" | "parallel_iyun";
  readonly sectionId: string;
  readonly yearNum: number;
  readonly yearHe: string;
  readonly courtId?: string;
  readonly streamId?: string;
  readonly badgeLabel: string;
  readonly chipText: string;
  readonly chipYearOnly: string;
  readonly headerHe: string;
  readonly questionHe: string;
  readonly href: string;
}

type TopicPillarId = "concepts" | "questions" | "bridges" | "lineage" | "explore";

const SUBTAB_TO_PILLAR: Readonly<Record<TopicSubtab, TopicPillarId>> = {
  concepts: "concepts",
  primers: "concepts",
  meshalim: "concepts",
  questions: "questions",
  motifs: "questions",
  bridges: "bridges",
  lineage: "lineage",
  dynasty: "lineage",
  expounders: "lineage",
  river: "explore",
  graph: "explore",
  node: "concepts",
};

interface ChildTabSpec {
  readonly id: TopicSubtab;
  readonly getLabel: (dict: UiStrings) => string;
}

const PILLAR_CHILD_TABS: Readonly<Record<TopicPillarId, readonly ChildTabSpec[]>> = {
  concepts: [
    { id: "concepts", getLabel: (d) => d.subtabConcepts },
    { id: "primers", getLabel: (d) => d.subtabPrimers },
    { id: "meshalim", getLabel: (d) => d.subtabMeshalim },
  ],
  questions: [
    { id: "questions", getLabel: (d) => d.subtabQuestions },
    { id: "motifs", getLabel: (d) => d.subtabMotifs },
  ],
  bridges: [],
  lineage: [
    { id: "lineage", getLabel: (d) => d.subtabLineage },
    { id: "dynasty", getLabel: (d) => d.subtabDynasty },
    { id: "expounders", getLabel: (d) => d.subtabExpounders },
  ],
  explore: [
    { id: "river", getLabel: (d) => d.subtabRiver },
    { id: "graph", getLabel: (d) => d.subtabGraphExplorer },
  ],
};

const MOTIF_CUE_FAMILY_ORDER: readonly string[] = [
  "mefarshim",
  "kabbalah_chachmei_haemet",
  "rishonim_acharonim",
  "seforim_general",
];

const QUESTION_SECTION_IDS: readonly string[] = ["kushya-matrix", "kushya-single"];
const BRIDGE_SECTION_IDS: readonly string[] = ["halacha-bridges", "rare-pairs"];
const STREAM_ORDER_LINEAGE: readonly string[] = [
  "kotzk_gur_peshischa",
  "classic_chassidus",
  "izhbitz_radzin_lublin",
  "maharal",
  "kabbalah_rishonim",
];
const STREAM_ORDER_BRIDGES: readonly string[] = [
  "sochatchov_avnei_nezer",
  "lomdus_halacha",
  "kabbalah_rishonim",
];
const ERA_BAND_ORDER: readonly string[] = [
  "pre_wwi_sochatchov",
  "wwi_refugee_lodz",
  "post_wwi_poland_otwock",
];
const CONCEPTS_GROUP_IDS: readonly string[] = ["facet", "sub_facet", "parsha", "frequency", "alefbet"];
const QUESTIONS_GROUP_IDS: readonly string[] = ["kind", "parsha", "era", "anchor_tier"];
const BRIDGES_GROUP_IDS: readonly string[] = ["stream", "work_family", "parsha"];
const MESHALIM_GROUP_IDS: readonly string[] = ["imagery", "nimshal", "parsha", "frequency"];
const LINEAGE_GROUP_IDS: readonly string[] = ["stream", "parsha", "era"];
const EXPOUNDERS_GROUP_IDS: readonly string[] = ["tier", "book", "multi_angle", "expounder_tier"];
const MOTIFS_GROUP_IDS: readonly string[] = ["cue_family", "witness_stream", "parsha", "witness_count"];

function formatOccSectionLabel(
  uiLang: UiLang,
  tocEntry: TocEntry | undefined,
  parshaId: string | undefined,
  maamarId: string,
): string {
  const secId = tocEntry?.section_id ?? parshaId ?? "";
  const secHe = tocEntry?.section_title_he ?? "";
  if (secId !== "" || secHe !== "") {
    return sectionTitleUi(uiLang, secId, secHe);
  }
  return sectionTitleUi(uiLang, maamarId, "");
}

interface TopicsConceptsTabProps {
  readonly topics: TopicsDocument | null;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly q: string;
  readonly actions: Partial<AppBridgeActions>;
}

const TopicsConceptsTab = memo(function TopicsConceptsTab({
  topics,
  tocById,
  uiLang,
  q,
  actions,
}: TopicsConceptsTabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const params = useTopicsViewParams("facet", CONCEPTS_GROUP_IDS);

  const facetsById = useMemo<Readonly<Record<string, TopicFacet>>>(() => {
    const map: Record<string, TopicFacet> = {};
    for (const f of topics?.facets ?? []) map[f.facet_id] = f;
    return map;
  }, [topics]);

  const facetLabelFor = useCallback(
    (facetId: string): string => {
      const facet = facetsById[facetId];
      return uiLang === "en"
        ? FACET_LABELS_EN[facetId] ?? facet?.label_he ?? facetId
        : facet?.label_he ?? FACET_LABELS_EN[facetId] ?? facetId;
    },
    [facetsById, uiLang],
  );

  const searchFiltered = useMemo<readonly TopicItem[]>(() => {
    if (topics === null) return [];
    if (q === "") return topics.topics;
    return topics.topics.filter((top) =>
      matchesQuery(
        [
          top.term_he,
          ...(top.aliases_he ?? []),
          top.glossary_definition_he,
          FACET_LABELS_EN[top.facet_id] ?? "",
          facetsById[top.facet_id]?.label_he ?? "",
          top.sub_facet_id !== undefined ? dict.avodahSubFacetLabels[top.sub_facet_id] ?? "" : "",
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [dict.avodahSubFacetLabels, facetsById, topics, q]);

  const groupKeyFor = useCallback(
    (top: TopicItem): string => {
      if (params.groupBy === "sub_facet") {
        return top.sub_facet_id ?? top.facet_id;
      }
      if (params.groupBy === "parsha") {
        return dominantValue(
          top.occurrences.map((o) => tocById[o.maamar_id]?.section_id ?? ""),
          "other",
        );
      }
      if (params.groupBy === "frequency") {
        return classifyFrequencyBucket(top.occurrences.length);
      }
      if (params.groupBy === "alefbet") {
        return extractHebrewInitial(top.term_he);
      }
      return top.facet_id;
    },
    [params.groupBy, tocById],
  );

  const groupLabelFor = useCallback(
    (gid: string): string => {
      if (params.groupBy === "sub_facet") {
        return dict.avodahSubFacetLabels[gid] ?? facetLabelFor(gid);
      }
      if (params.groupBy === "parsha") return sectionTitleUi(uiLang, gid, "");
      if (params.groupBy === "frequency") return dict.topicsFrequencyLabels[gid] ?? gid;
      if (params.groupBy === "alefbet") return gid;
      return facetLabelFor(gid);
    },
    [dict.avodahSubFacetLabels, dict.topicsFrequencyLabels, facetLabelFor, params.groupBy, uiLang],
  );

  const groupOrder = useMemo<readonly string[]>(() => {
    const baseFacets = (topics?.facets ?? []).map((f) => f.facet_id);
    if (params.groupBy === "sub_facet") {
      return [...baseFacets.filter((f) => f !== "avodas_hashem_and_nefesh"), ...AVODAH_SUB_FACET_ORDER];
    }
    if (params.groupBy === "frequency") return ["high", "medium", "single"];
    if (params.groupBy === "alefbet") {
      const letters = new Set<string>();
      for (const top of searchFiltered) letters.add(extractHebrewInitial(top.term_he));
      return Array.from(letters).sort((a, b) => a.localeCompare(b, "he"));
    }
    if (params.groupBy === "parsha") {
      const counts = new Map<string, number>();
      for (const top of searchFiltered) {
        const k = groupKeyFor(top);
        counts.set(k, (counts.get(k) ?? 0) + 1);
      }
      return Array.from(counts.entries())
        .sort((a, b) => b[1] - a[1])
        .map(([k]) => k);
    }
    const seen = new Set(baseFacets);
    for (const top of searchFiltered) {
      if (!seen.has(top.facet_id)) {
        seen.add(top.facet_id);
        baseFacets.push(top.facet_id);
      }
    }
    return baseFacets;
  }, [groupKeyFor, params.groupBy, searchFiltered, topics]);

  const filterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const top of searchFiltered) {
      const k = groupKeyFor(top);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    return groupOrder
      .map((gid) => ({
        id: gid,
        label: groupLabelFor(gid),
        count: counts.get(gid) ?? 0,
      }))
      .filter((opt) => opt.count > 0 || params.activeCat === opt.id);
  }, [groupKeyFor, groupLabelFor, groupOrder, params.activeCat, searchFiltered]);

  const grouped = useMemo(() => {
    const map = new Map<string, TopicItem[]>();
    for (const top of searchFiltered) {
      const k = groupKeyFor(top);
      if (params.activeCat !== null && k !== params.activeCat) continue;
      const list = map.get(k) ?? [];
      list.push(top);
      map.set(k, list);
    }
    return groupOrder
      .map((gid) => ({
        id: gid,
        label: groupLabelFor(gid),
        items: sortItemsByMode(map.get(gid) ?? [], params.sortBy, {
          getCount: (t) => t.occurrences.length,
          getLabel: (t) => t.term_he,
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [groupKeyFor, groupLabelFor, groupOrder, params.activeCat, params.sortBy, searchFiltered]);

  const sectionIds = useMemo(
    () => grouped.map((g) => `facet-${params.groupBy}-${g.id}`),
    [grouped, params.groupBy],
  );
  const collapseState = useCollapsibleCategories(sectionIds, `concepts-${params.groupBy}`);

  const groupOptions = useMemo<readonly GroupByOption[]>(
    () => [
      { id: "facet", label: dict.topicsGroupLabels["facet"] ?? "Topic" },
      { id: "sub_facet", label: dict.topicsGroupLabels["sub_facet"] ?? "Sub-Facet" },
      { id: "parsha", label: dict.topicsGroupLabels["parsha"] ?? "Parsha" },
      { id: "frequency", label: dict.topicsGroupLabels["frequency"] ?? "Frequency" },
      { id: "alefbet", label: dict.topicsGroupLabels["alefbet"] ?? "A–Z" },
    ],
    [dict.topicsGroupLabels],
  );

  const sortOptions = useMemo(() => buildTopicsSortOptions(dict), [dict]);
  const activeFilterLabel =
    params.activeCat !== null
      ? filterOptions.find((o) => o.id === params.activeCat)?.label ?? null
      : null;

  if (topics === null) {
    return (
      <section data-topics-section="concepts">
        <div className="loading-state" dir={dir}>
          {dict.loadingCorpus}
        </div>
      </section>
    );
  }

  const isCompact = params.density === "compact";

  return (
    <section data-topics-section="concepts">
      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={dict.topicsFilterByCategoryAria}
        totalCount={searchFiltered.length}
        options={filterOptions}
        activeId={params.activeCat}
        onSelect={(id) => {
          params.setActiveCat(id);
          if (id !== null) collapseState.expandSection(`facet-${params.groupBy}-${id}`);
        }}
        collapseState={collapseState}
        groupOptions={groupOptions}
        activeGroupId={params.groupBy}
        onSelectGroup={params.setGroupBy}
        sortOptions={sortOptions}
        activeSort={params.sortBy}
        onSelectSort={params.setSortBy}
        density={params.density}
        onSelectDensity={params.setDensity}
        jumpSections={grouped.map((g) => ({
          id: `facet-${params.groupBy}-${g.id}`,
          label: g.label,
          count: g.items.length,
        }))}
        dataTestId="concepts"
      />

      {grouped.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noTopicsFound}
        </p>
      ) : (
        grouped.map((group, gIdx) => {
          const secId = `facet-${params.groupBy}-${group.id}`;
          const hideHeader = shouldHideSingleMatchedHeader(
            grouped.length,
            activeFilterLabel,
            group.label,
          );
          return (
            <CollapsibleTopicSection
              key={secId}
              id={secId}
              heading={group.label}
              count={group.items.length}
              hideHeader={hideHeader}
              dir={dir}
              collapsed={collapseState.collapsedSections.has(secId)}
              onToggle={collapseState.toggleSection}
              marginTop={gIdx > 0 ? "1.1rem" : undefined}
            >
              <ProgressiveBatchList
                key={`${q}\0${params.groupBy}\0${group.id}\0${params.sortBy}`}
                items={group.items}
                uiLang={uiLang}
                initialCount={40}
                stepCount={80}
                renderItem={(top) => {
                  // Orthogonal tag rule: NEVER repeat the enclosing section header on cards!
                  let secondaryTag: { readonly text: string; readonly onClick: () => void; readonly filterAttr: string } | null = null;
                  if (params.groupBy === "facet" && top.sub_facet_id !== undefined) {
                    const sfLbl = dict.avodahSubFacetLabels[top.sub_facet_id] ?? "";
                    if (sfLbl !== "") {
                      const sfId = top.sub_facet_id;
                      secondaryTag = {
                        text: sfLbl,
                        filterAttr: sfId,
                        onClick: () => {
                          params.setGroupAndCat("sub_facet", sfId);
                        },
                      };
                    }
                  } else if (params.groupBy !== "facet" && params.groupBy !== "sub_facet") {
                    const fLbl = facetLabelFor(top.facet_id);
                    if (fLbl !== "") {
                      const fId = top.facet_id;
                      secondaryTag = {
                        text: fLbl,
                        filterAttr: fId,
                        onClick: () => {
                          params.setGroupAndCat("facet", fId);
                        },
                      };
                    }
                  }

                  return (
                    <div key={top.topic_id} className={`index-card${isCompact ? " is-compact" : ""}`}>
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "0.6rem",
                          flexWrap: "wrap",
                          marginBottom: isCompact ? "0.15rem" : "0.35rem",
                        }}
                      >
                        <h3 dir="rtl">{top.term_he}</h3>
                        <div style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}>
                          {isCompact && (
                            <span className="occ-chip" dir="ltr">
                              {String(top.occurrences.length)}
                            </span>
                          )}
                          {secondaryTag !== null && (
                            <button
                              type="button"
                              className="occ-chip era filter-chip-btn"
                              data-topic-facet-filter={secondaryTag.filterAttr}
                              dir={dir}
                              onClick={secondaryTag.onClick}
                            >
                              {secondaryTag.text}
                            </button>
                          )}
                        </div>
                      </div>
                      <p className="glossary-def" dir="rtl">
                        {top.glossary_definition_he}
                      </p>
                      <div className="locus-chips">
                        {top.occurrences.map((occ, idx) => {
                          const te = tocById[occ.maamar_id];
                          const secLbl = formatOccSectionLabel(uiLang, te, undefined, occ.maamar_id);
                          const yrLbl =
                            te !== undefined
                              ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                              : "";
                          const href =
                            actions.buildMaamarUrl?.(occ.maamar_id, {
                              seg: occ.seg_indices[0] ?? null,
                            }) ?? `/maamar/${occ.maamar_id}`;
                          const chipMeta = yrLbl !== "" ? `${secLbl} · ${yrLbl}` : secLbl;
                          const chipLabel = te?.header_he ?? top.term_he;
                          return (
                            <a
                              key={`${top.topic_id}-${occ.maamar_id}-${String(idx)}`}
                              className="locus-chip"
                              href={href}
                              aria-haspopup="dialog"
                              onClick={(e) => {
                                handleMaamarChipClick(e, {
                                  id: `topic-occ:${top.topic_id}:${occ.maamar_id}:${String(occ.seg_indices[0] ?? 0)}`,
                                  maamarId: occ.maamar_id,
                                  labelHe: chipLabel,
                                  subLabelHe: chipMeta,
                                  segIndex: occ.seg_indices[0] ?? null,
                                  href,
                                  biurNoteHe: occ.angle_summary_he,
                                });
                              }}
                            >
                              <div className="chip-meta-en" dir={dir}>
                                {chipMeta}
                              </div>
                              <div dir="rtl">{occ.angle_summary_he ?? ""}</div>
                            </a>
                          );
                        })}
                      </div>
                    </div>
                  );
                }}
              />
            </CollapsibleTopicSection>
          );
        })
      )}
    </section>
  );
});

interface KushyaIndexQuestionRecord {
  readonly maamar_id: string;
  readonly header_he?: string;
  readonly title_he?: string;
  readonly section_id?: string;
  readonly section_title_he?: string;
  readonly year_he?: string;
  readonly year_numeric?: number;
  readonly year_num?: number;
  readonly kind?: string;
  readonly kushya_id?: string;
  readonly label_he?: string;
  readonly question_he?: string;
  readonly guiding_question_he?: string;
  readonly raised_in_seg?: number;
  readonly seg_index?: number;
  readonly parallel_id?: string;
  readonly target_sefer_he?: string;
  readonly court_id?: string;
  readonly intellectual_stream?: string;
}

interface KushyaIndexPayload {
  readonly kushya_matrix?: GraphDocument["kushya_matrix"];
  readonly single_questions?: readonly KushyaIndexQuestionRecord[];
  readonly questions?: readonly KushyaIndexQuestionRecord[];
  readonly items?: readonly KushyaIndexQuestionRecord[];
}

interface TopicsQuestionsTabProps {
  readonly graph: GraphDocument | null;
  readonly kushyaIndexPath: string;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly q: string;
  readonly actions: Partial<AppBridgeActions>;
}

const TopicsQuestionsTab = memo(function TopicsQuestionsTab({
  graph,
  kushyaIndexPath,
  tocById,
  uiLang,
  q,
  actions,
}: TopicsQuestionsTabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const hasKushyaShard = hasDataModule(kushyaIndexPath);
  const params = useTopicsViewParams("kind", QUESTIONS_GROUP_IDS);
  const [activeAnchorRef, setActiveAnchorRef] = useState<string | null>(null);
  const [activeSectionFilter, setActiveSectionFilter] = useState<string | null>(null);

  const showMatrixSection =
    params.groupBy === "kind" &&
    (params.activeCat === null || params.activeCat === "recurring");
  const showSingleSection =
    params.groupBy === "kind" &&
    (params.activeCat === null ||
      params.activeCat === "discourse_kushya" ||
      params.activeCat === "parallel_iyun");
  const visibleQuestionSectionIds = useMemo(() => {
    const ids: string[] = [];
    if (showMatrixSection) ids.push("kushya-matrix");
    if (showSingleSection) ids.push("kushya-single");
    return ids.length > 0 ? ids : QUESTION_SECTION_IDS;
  }, [showMatrixSection, showSingleSection]);
  const kindCollapse = useCollapsibleCategories(visibleQuestionSectionIds, "questions-kind");

  const isKushyaOpen =
    params.groupBy !== "kind" ||
    !kindCollapse.collapsedSections.has("kushya-matrix") ||
    !kindCollapse.collapsedSections.has("kushya-single");
  const { data: kushyaDoc, isLoading: kushyaLoading } = useQuery({
    ...kushyaIndexQueryOptions<KushyaIndexPayload>(kushyaIndexPath),
    enabled: hasKushyaShard && isKushyaOpen,
  });

  const matrixSource = kushyaDoc?.kushya_matrix ?? graph?.kushya_matrix;

  const baseMatrixCards = useMemo(() => {
    const raw = matrixSource ?? [];
    return raw.filter((km) => {
      if (
        activeAnchorRef !== null &&
        !(km.anchor_refs ?? []).some(
          (ar) => formatRefUi(ar.sefaria_ref, ar.display_he) === activeAnchorRef,
        )
      ) {
        return false;
      }
      if (
        activeSectionFilter !== null &&
        !km.occurrences.some(
          (o) => (tocById[o.maamar_id]?.section_id ?? o.parsha_id ?? "") === activeSectionFilter,
        )
      ) {
        return false;
      }
      if (q === "") return true;
      return matchesQuery(
        [
          km.label_he,
          km.question_summary_he ?? "",
          ...(km.anchor_refs ?? []).flatMap((ar) => [ar.display_he ?? "", ar.sefaria_ref]),
          ...km.occurrences.flatMap((o) => [
            o.title_he,
            o.year_he ?? "",
            formatHebrewYearDisplay(o.year_he ?? ""),
          ]),
        ],
        q,
        { domain: "topic" },
      );
    });
  }, [activeAnchorRef, activeSectionFilter, matrixSource, q, tocById]);

  const allSingleItems = useMemo<readonly SingleQuestionItem[]>(() => {
    const rawList =
      kushyaDoc?.single_questions ??
      kushyaDoc?.questions ??
      kushyaDoc?.items ??
      [];
    if (rawList.length > 0) {
      const items: SingleQuestionItem[] = [];
      for (let idx = 0; idx < rawList.length; idx += 1) {
        const rec = rawList[idx];
        if (rec === undefined) continue;
        const entry = tocById[rec.maamar_id];
        const headerHe = rec.header_he ?? rec.title_he ?? entry?.header_he ?? rec.maamar_id;
        const secId = rec.section_id ?? entry?.section_id ?? "";
        const secTitleHe = rec.section_title_he ?? entry?.section_title_he ?? "";
        const yrHe = rec.year_he ?? entry?.year_he ?? "";
        const yrNum = rec.year_numeric ?? rec.year_num ?? entry?.year_numeric ?? 0;
        const secLbl = sectionTitleUi(uiLang, secId, secTitleHe);
        const yrLbl = yearDisplayUi(uiLang, yrHe, yrNum > 0 ? yrNum : undefined);
        const chipText = `${secLbl} · ${yrLbl}`;
        const qText = (rec.question_he ?? rec.guiding_question_he ?? "").trim();
        if (qText === "") continue;
        const isParallel =
          rec.kind === "parallel" ||
          rec.kind === "parallel_iyun" ||
          (rec.parallel_id !== undefined && rec.parallel_id !== "");
        const segNum = rec.raised_in_seg ?? rec.seg_index ?? 1;

        if (
          q !== "" &&
          !matchesQuery(
            [
              qText,
              rec.label_he ?? "",
              rec.target_sefer_he ?? "",
              headerHe,
              secTitleHe,
              SECTION_LABELS_EN[secId] ?? "",
            ],
            q,
            { domain: "topic" },
          )
        ) {
          continue;
        }

        const badgeLabel = isParallel
          ? dict.kindParallelIyun(seferTitleUi(rec.target_sefer_he ?? ""))
          : dict.kindDiscourseKushya;
        const href = isParallel
          ? actions.buildMaamarUrl?.(rec.maamar_id, {
              seg: segNum,
              parallel: rec.parallel_id ?? null,
            }) ??
            `/maamar/${rec.maamar_id}/${String(segNum)}?parallel=${rec.parallel_id ?? ""}`
          : actions.buildMaamarUrl?.(rec.maamar_id, {
              seg: segNum,
              kushya: rec.kushya_id ?? null,
            }) ??
            `/maamar/${rec.maamar_id}/${String(segNum)}`;

        items.push({
          key: `${rec.maamar_id}-${rec.kushya_id ?? rec.parallel_id ?? String(idx)}`,
          kind: isParallel ? "parallel_iyun" : "discourse_kushya",
          sectionId: secId,
          yearNum: yrNum,
          yearHe: yrHe,
          ...(rec.court_id !== undefined && rec.court_id !== "" ? { courtId: rec.court_id } : {}),
          ...(rec.intellectual_stream !== undefined && rec.intellectual_stream !== ""
            ? { streamId: rec.intellectual_stream }
            : {}),
          badgeLabel,
          chipText,
          chipYearOnly: yrLbl,
          headerHe,
          questionHe: qText,
          href,
        });
      }
      return items;
    }

    // Fallback derived from recurring kushya_matrix occurrences if shard not yet built
    const fallback: SingleQuestionItem[] = [];
    for (const km of matrixSource ?? []) {
      for (const occ of km.occurrences) {
        const qText = (occ.kushya_excerpt_he ?? km.question_summary_he ?? km.label_he).trim();
        if (qText === "") continue;
        const entry = tocById[occ.maamar_id];
        const headerHe = entry?.header_he ?? occ.title_he;
        const secId = entry?.section_id ?? occ.parsha_id ?? "";
        const secTitleHe = entry?.section_title_he ?? "";
        const yrHe = entry?.year_he ?? occ.year_he ?? "";
        const yrNum = entry?.year_numeric ?? occ.year_num ?? 0;
        if (
          q !== "" &&
          !matchesQuery(
            [qText, km.label_he, headerHe, secTitleHe, SECTION_LABELS_EN[secId] ?? ""],
            q,
            { domain: "topic" },
          )
        ) {
          continue;
        }
        const secLbl = sectionTitleUi(uiLang, secId, secTitleHe);
        const yrLbl = yearDisplayUi(uiLang, yrHe, yrNum > 0 ? yrNum : undefined);
        fallback.push({
          key: `${km.kushya_id}-${occ.maamar_id}-${String(occ.seg_index)}`,
          kind: "discourse_kushya",
          sectionId: secId,
          yearNum: yrNum,
          yearHe: yrHe,
          badgeLabel: dict.kindDiscourseKushya,
          chipText: `${secLbl} · ${yrLbl}`,
          chipYearOnly: yrLbl,
          headerHe,
          questionHe: qText,
          href:
            actions.buildMaamarUrl?.(occ.maamar_id, {
              seg: occ.seg_index,
              kushya: null,
            }) ?? `/maamar/${occ.maamar_id}/${String(occ.seg_index)}`,
        });
      }
    }
    return fallback;
  }, [actions, dict, kushyaDoc, matrixSource, q, tocById, uiLang]);

  const sectionFilteredSingle = useMemo(
    () =>
      activeSectionFilter === null
        ? allSingleItems
        : allSingleItems.filter((item) => item.sectionId === activeSectionFilter),
    [activeSectionFilter, allSingleItems],
  );

  const kindOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const kushyaCount = sectionFilteredSingle.filter((i) => i.kind === "discourse_kushya").length;
    const parallelCount = sectionFilteredSingle.filter((i) => i.kind === "parallel_iyun").length;
    return [
      { id: "recurring", label: dict.questionsFilterRecurring, count: baseMatrixCards.length },
      { id: "discourse_kushya", label: dict.questionsFilterKushya, count: kushyaCount },
      { id: "parallel_iyun", label: dict.questionsFilterParallel, count: parallelCount },
    ].filter((opt) => opt.count > 0 || params.activeCat === opt.id);
  }, [baseMatrixCards.length, dict, params.activeCat, sectionFilteredSingle]);

  const altGroupKey = useCallback(
    (item: SingleQuestionItem): string => {
      if (params.groupBy === "era") return inferEraBandId(item.yearNum, item.yearHe);
      if (params.groupBy === "anchor_tier") {
        return item.kind === "parallel_iyun" ? "6" : "2";
      }
      return item.sectionId || "other";
    },
    [params.groupBy],
  );

  const altGroupLabel = useCallback(
    (gid: string): string => {
      if (params.groupBy === "era") return eraLabelUi(uiLang, gid, gid);
      if (params.groupBy === "anchor_tier") {
        return formatSourceTierLabel(Number(gid) as 1 | 2 | 3 | 4 | 5 | 6 | 7, uiLang);
      }
      return sectionTitleUi(uiLang, gid, "");
    },
    [params.groupBy, uiLang],
  );

  const altGrouped = useMemo(() => {
    if (params.groupBy === "kind") return [];
    const map = new Map<string, SingleQuestionItem[]>();
    for (const item of allSingleItems) {
      const k = altGroupKey(item);
      if (params.activeCat !== null && k !== params.activeCat) continue;
      const list = map.get(k) ?? [];
      list.push(item);
      map.set(k, list);
    }
    const order =
      params.groupBy === "era"
        ? ERA_BAND_ORDER
        : params.groupBy === "anchor_tier"
          ? CHRONOLOGY_TIER_ORDER.map(String)
          : Array.from(map.keys()).sort((a, b) => (map.get(b)?.length ?? 0) - (map.get(a)?.length ?? 0));
    return order
      .map((gid) => ({
        id: gid,
        label: altGroupLabel(gid),
        items: sortItemsByMode(map.get(gid) ?? [], params.sortBy, {
          getLabel: (i) => i.headerHe,
          getYear: (i) => (i.yearNum > 0 ? i.yearNum : 9999),
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [allSingleItems, altGroupKey, altGroupLabel, params.activeCat, params.groupBy, params.sortBy]);

  const altFilterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (params.groupBy === "kind") return [];
    const counts = new Map<string, number>();
    for (const item of allSingleItems) {
      const k = altGroupKey(item);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([id, count]) => ({ id, label: altGroupLabel(id), count }));
  }, [allSingleItems, altGroupKey, altGroupLabel, params.groupBy]);

  const altSectionIds = useMemo(
    () => altGrouped.map((g) => `q-${params.groupBy}-${g.id}`),
    [altGrouped, params.groupBy],
  );
  const altCollapse = useCollapsibleCategories(altSectionIds, `questions-${params.groupBy}`);

  const availableSections = useMemo(() => {
    const counts = new Map<string, { readonly label: string; count: number }>();
    for (const item of allSingleItems) {
      if (item.sectionId === "") continue;
      const prev = counts.get(item.sectionId);
      if (prev !== undefined) prev.count += 1;
      else counts.set(item.sectionId, { label: sectionTitleUi(uiLang, item.sectionId, ""), count: 1 });
    }
    return Array.from(counts.entries())
      .map(([id, val]) => ({ id, ...val }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 8);
  }, [allSingleItems, uiLang]);

  const matrixCards = useMemo(
    () =>
      params.activeCat === "discourse_kushya" || params.activeCat === "parallel_iyun"
        ? []
        : sortItemsByMode(baseMatrixCards, params.sortBy, {
            getCount: (km) => km.occurrences.length,
            getLabel: (km) => km.label_he,
          }),
    [baseMatrixCards, params.activeCat, params.sortBy],
  );

  const singleItems = useMemo(() => {
    let base = sectionFilteredSingle;
    if (params.activeCat === "recurring") return [];
    if (params.activeCat === "discourse_kushya" || params.activeCat === "parallel_iyun") {
      base = sectionFilteredSingle.filter((i) => i.kind === params.activeCat);
    }
    return sortItemsByMode(base, params.sortBy, {
      getLabel: (i) => i.headerHe,
      getYear: (i) => (i.yearNum > 0 ? i.yearNum : 9999),
    });
  }, [params.activeCat, params.sortBy, sectionFilteredSingle]);

  const groupOptions = useMemo<readonly GroupByOption[]>(
    () => [
      { id: "kind", label: dict.topicsGroupLabels["kind"] ?? "Kind" },
      { id: "parsha", label: dict.topicsGroupLabels["parsha"] ?? "Parsha" },
      { id: "era", label: dict.topicsGroupLabels["era"] ?? "Era" },
      { id: "anchor_tier", label: dict.topicsGroupLabels["anchor_tier"] ?? "Tier" },
    ],
    [dict.topicsGroupLabels],
  );

  const sortOptions = useMemo(() => buildTopicsSortOptions(dict, true), [dict]);
  const activeCollapse = params.groupBy === "kind" ? kindCollapse : altCollapse;
  const activeFilterOptions = params.groupBy === "kind" ? kindOptions : altFilterOptions;
  const activeFilterLabel =
    params.activeCat !== null
      ? activeFilterOptions.find((o) => o.id === params.activeCat)?.label ?? null
      : null;
  const isCompact = params.density === "compact";

  const filterBarNode = (
    <TopicsCategoryFilterBar
      uiLang={uiLang}
      ariaLabel={dict.topicsFilterByCategoryAria}
      totalCount={
        params.groupBy === "kind"
          ? baseMatrixCards.length + sectionFilteredSingle.length
          : allSingleItems.length
      }
      options={activeFilterOptions}
      activeId={params.activeCat}
      onSelect={(id) => {
        params.setActiveCat(id);
        if (params.groupBy === "kind") {
          if (id === "recurring") kindCollapse.expandSection("kushya-matrix");
          else if (id === "discourse_kushya" || id === "parallel_iyun") {
            kindCollapse.expandSection("kushya-single");
          }
        } else if (id !== null) {
          altCollapse.expandSection(`q-${params.groupBy}-${id}`);
        }
      }}
      collapseState={activeCollapse}
      groupOptions={groupOptions}
      activeGroupId={params.groupBy}
      onSelectGroup={params.setGroupBy}
      sortOptions={sortOptions}
      activeSort={params.sortBy}
      onSelectSort={params.setSortBy}
      density={params.density}
      onSelectDensity={params.setDensity}
      jumpSections={
        params.groupBy !== "kind"
          ? altGrouped.map((g) => ({
              id: `q-${params.groupBy}-${g.id}`,
              label: g.label,
              count: g.items.length,
            }))
          : undefined
      }
      hasExtraActiveFilter={activeAnchorRef !== null || activeSectionFilter !== null}
      onClearAll={() => {
        setActiveAnchorRef(null);
        setActiveSectionFilter(null);
      }}
      dataTestId="questions"
      extraControls={
        params.groupBy === "kind" && availableSections.length > 1 ? (
          <>
            {availableSections.map((sec) => {
              const isAct = activeSectionFilter === sec.id;
              return (
                <button
                  key={`sec-${sec.id}`}
                  type="button"
                  className={`occ-chip era filter-chip-btn${isAct ? " active" : ""}`}
                  aria-pressed={isAct}
                  data-questions-section-filter={sec.id}
                  dir={dir}
                  onClick={() => {
                    setActiveSectionFilter(isAct ? null : sec.id);
                  }}
                >
                  {sec.label} ({String(sec.count)})
                </button>
              );
            })}
          </>
        ) : undefined
      }
    />
  );

  const renderSingleCard = (item: SingleQuestionItem): ReactNode => {
    const showGenericBadge =
      item.kind === "parallel_iyun" || params.groupBy !== "kind";
    const rightChip =
      params.groupBy === "parsha" ? item.chipYearOnly : item.chipText;
    const courtLbl =
      item.courtId !== undefined ? courtLabelUi(uiLang, item.courtId) : "";
    return (
      <a
        key={item.key}
        className={`index-card index-card-link${isCompact ? " is-compact" : ""}`}
        href={item.href}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.5rem",
            flexWrap: "wrap",
            marginBottom: isCompact ? "0.15rem" : "0.35rem",
          }}
        >
          <div style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}>
            {showGenericBadge && (
              <span className="kushya-badge" dir={dir}>
                {item.badgeLabel}
              </span>
            )}
            {courtLbl !== "" && (
              <span className="occ-chip era" dir={dir}>
                {courtLbl}
              </span>
            )}
          </div>
          <span className="occ-chip" dir={dir}>
            {rightChip}
          </span>
        </div>
        <h3 dir="rtl" style={{ fontSize: "1.05rem", marginBottom: isCompact ? "0.1rem" : "0.35rem" }}>
          {item.headerHe}
        </h3>
        <p className="glossary-def" dir="rtl" style={{ marginBottom: 0 }}>
          {item.questionHe}
        </p>
      </a>
    );
  };

  if (isKushyaOpen && ((hasKushyaShard && kushyaLoading) || (!hasKushyaShard && graph === null))) {
    return (
      <>
        {filterBarNode}
        <CollapsibleTopicSection
          id="kushya-matrix"
          heading={dict.kushyaMatrixHeading}
          dir={dir}
          collapsed={kindCollapse.collapsedSections.has("kushya-matrix")}
          onToggle={kindCollapse.toggleSection}
        >
          <div className="loading-state" dir={dir}>
            {dict.loadingQuestions}
          </div>
        </CollapsibleTopicSection>
        <CollapsibleTopicSection
          id="kushya-single"
          heading={dict.kushyaSingleHeading}
          dir={dir}
          collapsed={kindCollapse.collapsedSections.has("kushya-single")}
          onToggle={kindCollapse.toggleSection}
          marginTop="1.4rem"
        >
          <div className="loading-state" dir={dir}>
            {dict.loadingQuestions}
          </div>
        </CollapsibleTopicSection>
      </>
    );
  }

  if (params.groupBy !== "kind") {
    return (
      <>
        {filterBarNode}
        {altGrouped.length === 0 ? (
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        ) : (
          altGrouped.map((group, gIdx) => {
            const secId = `q-${params.groupBy}-${group.id}`;
            const hideHeader = shouldHideSingleMatchedHeader(
              altGrouped.length,
              activeFilterLabel,
              group.label,
            );
            return (
              <CollapsibleTopicSection
                key={secId}
                id={secId}
                heading={group.label}
                count={group.items.length}
                hideHeader={hideHeader}
                dir={dir}
                collapsed={altCollapse.collapsedSections.has(secId)}
                onToggle={altCollapse.toggleSection}
                marginTop={gIdx > 0 ? "1.1rem" : undefined}
              >
                <ProgressiveBatchList
                  key={`${q}\0${params.groupBy}\0${group.id}\0${params.sortBy}`}
                  items={group.items}
                  uiLang={uiLang}
                  initialCount={40}
                  stepCount={80}
                  renderItem={renderSingleCard}
                />
              </CollapsibleTopicSection>
            );
          })
        )}
      </>
    );
  }

  return (
    <>
      {filterBarNode}
      {showMatrixSection && (
        <CollapsibleTopicSection
          id="kushya-matrix"
          heading={dict.kushyaMatrixHeading}
          count={matrixCards.length}
          dir={dir}
          collapsed={kindCollapse.collapsedSections.has("kushya-matrix")}
          onToggle={kindCollapse.toggleSection}
        >
          {matrixCards.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            matrixCards.map((km) => (
              <div key={km.kushya_id} className={`index-card${isCompact ? " is-compact" : ""}`}>
                <h3 dir="rtl">{km.label_he}</h3>
                {!isCompact && (km.anchor_refs?.length ?? 0) > 0 && (
                  <div className="locus-chips" style={{ marginBottom: "0.5rem" }}>
                    {(km.anchor_refs ?? []).map((ar, idx) => {
                      const refLabel = formatRefUi(ar.sefaria_ref, ar.display_he);
                      const isActiveTag = activeAnchorRef === refLabel;
                      return (
                        <button
                          key={`${km.kushya_id}-ar-${String(idx)}`}
                          type="button"
                          className={`occ-chip era filter-chip-btn${isActiveTag ? " active" : ""}`}
                          aria-pressed={isActiveTag}
                          data-topic-tag-filter={refLabel}
                          dir="rtl"
                          onClick={() => {
                            setActiveAnchorRef((prev) => (prev === refLabel ? null : refLabel));
                          }}
                        >
                          {refLabel}
                        </button>
                      );
                    })}
                  </div>
                )}
                {km.question_summary_he !== undefined &&
                  km.question_summary_he !== "" && (
                    <p className="glossary-def" dir="rtl">
                      {km.question_summary_he}
                    </p>
                  )}
                <div className="locus-chips">
                  {km.occurrences.map((occ, idx) => {
                    const te = tocById[occ.maamar_id];
                    const secLbl = formatOccSectionLabel(uiLang, te, occ.parsha_id, occ.maamar_id);
                    const yrLbl =
                      te !== undefined
                        ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                        : formatHebrewYearDisplay(occ.year_he ?? "");
                    const href =
                      actions.buildMaamarUrl?.(occ.maamar_id, { seg: occ.seg_index }) ??
                      `/maamar/${occ.maamar_id}/${String(occ.seg_index)}`;
                    const chipMeta = `${secLbl} · ${yrLbl}`;
                    return (
                      <a
                        key={`${km.kushya_id}-occ-${occ.maamar_id}-${String(idx)}`}
                        className="locus-chip"
                        href={href}
                        aria-haspopup="dialog"
                        onClick={(e) => {
                          handleMaamarChipClick(e, {
                            id: `kushya-occ:${km.kushya_id}:${occ.maamar_id}:${String(occ.seg_index)}`,
                            maamarId: occ.maamar_id,
                            labelHe: occ.title_he,
                            subLabelHe: chipMeta,
                            segIndex: occ.seg_index,
                            href,
                            fragmentHe: occ.kushya_excerpt_he,
                          });
                        }}
                      >
                        <div className="chip-meta-en" dir={dir}>
                          {chipMeta}
                        </div>
                        <div dir="rtl">{occ.title_he}</div>
                        {occ.kushya_excerpt_he !== undefined &&
                          occ.kushya_excerpt_he !== "" && (
                            <div className="text-muted-sm" dir="rtl">
                              {occ.kushya_excerpt_he}
                            </div>
                          )}
                      </a>
                    );
                  })}
                </div>
              </div>
            ))
          )}
        </CollapsibleTopicSection>
      )}

      {showSingleSection && (
        <CollapsibleTopicSection
          id="kushya-single"
          heading={dict.kushyaSingleHeading}
          count={singleItems.length}
          dir={dir}
          collapsed={kindCollapse.collapsedSections.has("kushya-single")}
          onToggle={kindCollapse.toggleSection}
          marginTop={showMatrixSection ? "1.4rem" : undefined}
        >
          {singleItems.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            <ProgressiveBatchList
              key={`${q}\0${params.activeCat ?? ""}\0${activeSectionFilter ?? ""}\0${params.sortBy}`}
              items={singleItems}
              uiLang={uiLang}
              renderItem={renderSingleCard}
            />
          )}
        </CollapsibleTopicSection>
      )}
    </>
  );
});

interface TopicsGraphSubtabProps {
  readonly topicSubtab: "bridges" | "meshalim" | "lineage" | "expounders";
  readonly graph: GraphDocument | null;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly q: string;
  readonly actions: Partial<AppBridgeActions>;
}

const TopicsGraphSubtab = memo(function TopicsGraphSubtab({
  topicSubtab,
  graph,
  tocById,
  uiLang,
  q,
  actions,
}: TopicsGraphSubtabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const bridgeParams = useTopicsViewParams("stream", BRIDGES_GROUP_IDS);
  const mashalParams = useTopicsViewParams("imagery", MESHALIM_GROUP_IDS);
  const lineageParams = useTopicsViewParams("stream", LINEAGE_GROUP_IDS);
  const expParams = useTopicsViewParams("tier", EXPOUNDERS_GROUP_IDS);

  const hasSourcesIndexFile = hasDataModule("data/indexes/sources_manifest.json");
  const { data: sourcesDoc } = useQuery({
    ...sourcesIndexQueryOptions(),
    enabled: topicSubtab === "expounders" && hasSourcesIndexFile,
  });

  const hasExpoundersPillar = hasDataModule(GRAPH_PILLAR_PATHS.expounders);
  const { data: expoundersPillarDoc, isLoading: expoundersLoading } = useQuery({
    ...graphPillarQueryOptions("expounders"),
    enabled:
      topicSubtab === "expounders" &&
      graph?.citation_expounder_graph === undefined &&
      hasExpoundersPillar,
  });

  const searchClusters = useMemo(() => {
    if (graph === null || topicSubtab !== "bridges") return [];
    const raw = graph.halacha_bridge_graph ?? [];
    if (q === "") return raw;
    return raw.filter((b) =>
      matchesQuery(
        [
          b.halacha_display_he ?? "",
          b.halacha_work_he ?? "",
          b.halacha_ref ?? "",
          ...b.occurrences.flatMap((o) => [
            o.title_he,
            o.synthesis_excerpt_he ?? "",
          ]),
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [graph, topicSubtab, q]);

  const searchRarePairs = useMemo(() => {
    if (graph === null || topicSubtab !== "bridges") return [];
    const raw = graph.rare_pair_bridges ?? [];
    if (q === "") return raw;
    return raw.filter((rp) =>
      matchesQuery(
        [
          rp.display_a_he ?? "",
          rp.ref_a ?? "",
          rp.display_b_he ?? "",
          rp.ref_b ?? "",
          ...rp.maamar_occurrences.map((o) => o.title_he),
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [graph, topicSubtab, q]);

  const bridgeFilterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (topicSubtab !== "bridges") return [];
    if (bridgeParams.groupBy === "work_family") {
      const counts = new Map<string, number>();
      for (const b of searchClusters) {
        const wf = b.halacha_work_family ?? "other_halacha";
        counts.set(wf, (counts.get(wf) ?? 0) + 1);
      }
      return HALACHA_WORK_FAMILY_ORDER.map((wf) => ({
        id: wf,
        label: dict.halachaWorkFamilyLabels[wf] ?? wf,
        count: counts.get(wf) ?? 0,
      })).filter((opt) => opt.count > 0 || bridgeParams.activeCat === opt.id);
    }
    if (bridgeParams.groupBy === "parsha") {
      const counts = new Map<string, number>();
      for (const b of searchClusters) {
        const p = dominantValue(b.occurrences.map((o) => o.parsha_id ?? ""), "other");
        counts.set(p, (counts.get(p) ?? 0) + 1);
      }
      return Array.from(counts.entries())
        .sort((a, b) => b[1] - a[1])
        .map(([id, count]) => ({ id, label: sectionTitleUi(uiLang, id, ""), count }));
    }
    const counts = new Map<string, number>();
    for (const b of searchClusters) {
      const sk = b.halacha_stream ?? "";
      if (sk !== "") counts.set(sk, (counts.get(sk) ?? 0) + 1);
    }
    const order = [...STREAM_ORDER_BRIDGES];
    for (const k of counts.keys()) {
      if (!order.includes(k)) order.push(k);
    }
    const opts: CategoryFilterOption[] = order
      .map((sk) => ({
        id: sk,
        label: streamLabelUi(uiLang, { intellectual_stream: sk }),
        count: counts.get(sk) ?? 0,
      }))
      .filter((opt) => opt.count > 0 || bridgeParams.activeCat === opt.id);
    if (searchRarePairs.length > 0 || bridgeParams.activeCat === "rare_pairs") {
      opts.push({
        id: "rare_pairs",
        label: dict.bridgesFilterRarePairs,
        count: searchRarePairs.length,
      });
    }
    return opts;
  }, [bridgeParams.activeCat, bridgeParams.groupBy, dict.bridgesFilterRarePairs, dict.halachaWorkFamilyLabels, searchClusters, searchRarePairs.length, topicSubtab, uiLang]);

  const clusters = useMemo(() => {
    let base = searchClusters;
    if (bridgeParams.groupBy === "stream") {
      if (bridgeParams.activeCat === "rare_pairs") return [];
      if (bridgeParams.activeCat !== null) {
        base = base.filter((b) => b.halacha_stream === bridgeParams.activeCat);
      }
    } else if (bridgeParams.groupBy === "work_family" && bridgeParams.activeCat !== null) {
      base = base.filter((b) => (b.halacha_work_family ?? "other_halacha") === bridgeParams.activeCat);
    } else if (bridgeParams.groupBy === "parsha" && bridgeParams.activeCat !== null) {
      base = base.filter(
        (b) => dominantValue(b.occurrences.map((o) => o.parsha_id ?? ""), "other") === bridgeParams.activeCat,
      );
    }
    return sortItemsByMode(base, bridgeParams.sortBy, {
      getCount: (b) => b.occurrences.length,
      getLabel: (b) => b.halacha_display_he ?? b.halacha_work_he ?? "",
    });
  }, [bridgeParams.activeCat, bridgeParams.groupBy, bridgeParams.sortBy, searchClusters]);

  const rarePairs = useMemo(() => {
    if (bridgeParams.groupBy !== "stream") return [];
    if (bridgeParams.activeCat !== null && bridgeParams.activeCat !== "rare_pairs") return [];
    return sortItemsByMode(searchRarePairs, bridgeParams.sortBy, {
      getCount: (rp) => Math.round((rp.pair_idf_score ?? 0) * 100),
      getLabel: (rp) => rp.display_a_he ?? "",
    });
  }, [bridgeParams.activeCat, bridgeParams.groupBy, bridgeParams.sortBy, searchRarePairs]);

  const altBridgeGroups = useMemo(() => {
    if (topicSubtab !== "bridges" || bridgeParams.groupBy === "stream") return [];
    const map = new Map<string, (typeof clusters)[number][]>();
    for (const b of clusters) {
      const k =
        bridgeParams.groupBy === "work_family"
          ? b.halacha_work_family ?? "other_halacha"
          : dominantValue(b.occurrences.map((o) => o.parsha_id ?? ""), "other");
      const list = map.get(k) ?? [];
      list.push(b);
      map.set(k, list);
    }
    const order =
      bridgeParams.groupBy === "work_family"
        ? HALACHA_WORK_FAMILY_ORDER
        : Array.from(map.keys()).sort((a, b) => (map.get(b)?.length ?? 0) - (map.get(a)?.length ?? 0));
    return order
      .map((gid) => ({
        id: gid,
        label:
          bridgeParams.groupBy === "work_family"
            ? dict.halachaWorkFamilyLabels[gid] ?? gid
            : sectionTitleUi(uiLang, gid, ""),
        items: map.get(gid) ?? [],
      }))
      .filter((g) => g.items.length > 0);
  }, [bridgeParams.groupBy, clusters, dict.halachaWorkFamilyLabels, topicSubtab, uiLang]);

  const showHalachaSection = bridgeParams.activeCat !== "rare_pairs";
  const showRarePairsSection =
    bridgeParams.activeCat === null || bridgeParams.activeCat === "rare_pairs";
  const visibleBridgeSectionIds = useMemo(() => {
    if (bridgeParams.groupBy !== "stream") {
      return altBridgeGroups.map((g) => `br-${bridgeParams.groupBy}-${g.id}`);
    }
    const ids: string[] = [];
    if (showHalachaSection) ids.push("halacha-bridges");
    if (showRarePairsSection) ids.push("rare-pairs");
    return ids.length > 0 ? ids : BRIDGE_SECTION_IDS;
  }, [altBridgeGroups, bridgeParams.groupBy, showHalachaSection, showRarePairsSection]);
  const bridgesCollapse = useCollapsibleCategories(
    visibleBridgeSectionIds,
    `graph-subtab-bridges-${topicSubtab}-${bridgeParams.groupBy}`,
  );

  // Meshalim
  const searchMeshalim = useMemo(() => {
    if (graph === null || topicSubtab !== "meshalim") return [];
    const raw = graph.mashal_index ?? [];
    if (q === "") return raw;
    return raw.filter((item) =>
      matchesQuery(
        [
          item.title_he,
          ...(item.keywords_he ?? []),
          ...item.occurrences.flatMap((o) => [o.title_he, o.excerpt_he ?? ""]),
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [graph, topicSubtab, q]);

  const mashalKeyFor = useCallback(
    (item: (typeof searchMeshalim)[number]): string => {
      if (mashalParams.groupBy === "nimshal") return item.nimshal_facet_id ?? "avodas_hashem_and_nefesh";
      if (mashalParams.groupBy === "parsha") {
        return dominantValue(item.occurrences.map((o) => o.parsha_id ?? ""), "other");
      }
      if (mashalParams.groupBy === "frequency") return classifyFrequencyBucket(item.occurrences.length);
      return classifyMashalFamily(item.motif_key);
    },
    [mashalParams.groupBy],
  );

  const mashalLabelFor = useCallback(
    (gid: string): string => {
      if (mashalParams.groupBy === "nimshal") {
        return uiLang === "en"
          ? FACET_LABELS_EN[gid] ?? gid
          : FACET_LABELS_HE[gid] ?? FACET_LABELS_EN[gid] ?? gid;
      }
      if (mashalParams.groupBy === "parsha") {
        return gid === "other"
          ? uiLang === "en" ? "Other" : "אחר"
          : sectionTitleUi(uiLang, gid, "");
      }
      if (mashalParams.groupBy === "frequency") return dict.topicsFrequencyLabels[gid] ?? gid;
      return dict.mashalFamilyLabels[gid] ?? gid;
    },
    [dict.mashalFamilyLabels, dict.topicsFrequencyLabels, mashalParams.groupBy, uiLang],
  );

  const mashalFilterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (topicSubtab !== "meshalim") return [];
    const counts = new Map<string, number>();
    for (const item of searchMeshalim) {
      const k = mashalKeyFor(item);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    const order =
      mashalParams.groupBy === "imagery"
        ? MASHAL_FAMILY_ORDER
        : mashalParams.groupBy === "frequency"
          ? ["high", "medium", "single"]
          : Array.from(counts.keys()).sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0));
    return order
      .map((gid) => ({ id: gid, label: mashalLabelFor(gid), count: counts.get(gid) ?? 0 }))
      .filter((opt) => opt.count > 0 || mashalParams.activeCat === opt.id);
  }, [mashalKeyFor, mashalLabelFor, mashalParams.activeCat, mashalParams.groupBy, searchMeshalim, topicSubtab]);

  const groupedMeshalim = useMemo(() => {
    if (topicSubtab !== "meshalim") return [];
    const map = new Map<string, (typeof searchMeshalim)[number][]>();
    for (const item of searchMeshalim) {
      const k = mashalKeyFor(item);
      if (mashalParams.activeCat !== null && k !== mashalParams.activeCat) continue;
      const list = map.get(k) ?? [];
      list.push(item);
      map.set(k, list);
    }
    const order = mashalFilterOptions.map((o) => o.id);
    return order
      .map((gid) => ({
        id: gid,
        label: mashalLabelFor(gid),
        items: sortItemsByMode(map.get(gid) ?? [], mashalParams.sortBy, {
          getCount: (m) => m.occurrences.length,
          getLabel: (m) => m.title_he,
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [mashalFilterOptions, mashalKeyFor, mashalLabelFor, mashalParams.activeCat, mashalParams.sortBy, searchMeshalim, topicSubtab]);

  const meshalimSectionIds = useMemo(
    () => groupedMeshalim.map((g) => `mashal-${mashalParams.groupBy}-${g.id}`),
    [groupedMeshalim, mashalParams.groupBy],
  );
  const meshalimCollapse = useCollapsibleCategories(
    meshalimSectionIds,
    `graph-subtab-meshalim-${topicSubtab}-${mashalParams.groupBy}`,
  );

  // Lineage
  const searchTriads = useMemo(() => {
    if (graph === null || topicSubtab !== "lineage") return [];
    const raw = graph.lineage_triads ?? [];
    if (q === "") return raw;
    return raw.filter((trd) =>
      matchesQuery(
        [
          trd.title_he,
          trd.synthesis_summary_he ?? "",
          ...(trd.root_nodes ?? []).flatMap((n) => [
            n.target_sefer_he ?? "",
            n.author_he ?? "",
            n.display_ref_he ?? "",
          ]),
          ...(trd.avnei_nezer_nodes ?? []).flatMap((n) => [
            n.target_sefer_he ?? "",
            n.display_ref_he ?? "",
          ]),
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [graph, topicSubtab, q]);

  const lineageKeyFor = useCallback(
    (trd: (typeof searchTriads)[number]): string => {
      if (lineageParams.groupBy === "parsha") return trd.parsha_id ?? "other";
      if (lineageParams.groupBy === "era") {
        return inferEraBandId(tocById[trd.maamar_id]?.year_numeric, trd.year_he);
      }
      return trd.root_nodes?.[0]?.intellectual_stream ?? "other";
    },
    [lineageParams.groupBy, tocById],
  );

  const lineageLabelFor = useCallback(
    (gid: string): string => {
      if (lineageParams.groupBy === "parsha") return sectionTitleUi(uiLang, gid, "");
      if (lineageParams.groupBy === "era") return eraLabelUi(uiLang, gid, gid);
      return streamLabelUi(uiLang, { intellectual_stream: gid });
    },
    [lineageParams.groupBy, uiLang],
  );

  const lineageFilterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (topicSubtab !== "lineage") return [];
    const counts = new Map<string, number>();
    for (const trd of searchTriads) {
      const k = lineageKeyFor(trd);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    const order =
      lineageParams.groupBy === "era"
        ? ERA_BAND_ORDER
        : lineageParams.groupBy === "stream"
          ? [...STREAM_ORDER_LINEAGE, ...Array.from(counts.keys()).filter((k) => !STREAM_ORDER_LINEAGE.includes(k))]
          : Array.from(counts.keys()).sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0));
    return order
      .map((gid) => ({ id: gid, label: lineageLabelFor(gid), count: counts.get(gid) ?? 0 }))
      .filter((opt) => opt.count > 0 || lineageParams.activeCat === opt.id);
  }, [lineageKeyFor, lineageLabelFor, lineageParams.activeCat, lineageParams.groupBy, searchTriads, topicSubtab]);

  const groupedTriads = useMemo(() => {
    if (topicSubtab !== "lineage") return [];
    const map = new Map<string, (typeof searchTriads)[number][]>();
    for (const trd of searchTriads) {
      const k = lineageKeyFor(trd);
      if (lineageParams.activeCat !== null && k !== lineageParams.activeCat) continue;
      const list = map.get(k) ?? [];
      list.push(trd);
      map.set(k, list);
    }
    return lineageFilterOptions
      .map((o) => ({
        id: o.id,
        label: o.label,
        items: sortItemsByMode(map.get(o.id) ?? [], lineageParams.sortBy, {
          getLabel: (t) => t.title_he,
          getYear: (t) => tocById[t.maamar_id]?.year_numeric ?? 9999,
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [lineageFilterOptions, lineageKeyFor, lineageParams.activeCat, lineageParams.sortBy, searchTriads, tocById, topicSubtab]);

  const lineageSectionIds = useMemo(
    () => groupedTriads.map((g) => `lineage-${lineageParams.groupBy}-${g.id}`),
    [groupedTriads, lineageParams.groupBy],
  );
  const lineageCollapse = useCollapsibleCategories(
    lineageSectionIds,
    `graph-subtab-lineage-${topicSubtab}-${lineageParams.groupBy}`,
  );

  // Expounders
  const searchExpounders = useMemo(() => {
    if (topicSubtab !== "expounders") return [];
    const raw =
      graph?.citation_expounder_graph ??
      expoundersPillarDoc?.citation_expounder_graph ??
      [];
    if (raw.length === 0) return [];
    if (q === "") return raw;
    return raw.filter((entry) =>
      matchesQuery(
        [
          entry.display_he,
          entry.base_ref,
          ...entry.angles.flatMap((a) => [
            a.angle_label_he,
            ...a.sm_occurrences.map((o) => o.title_he),
            ...a.external_expounders.flatMap((e) => [e.display_he, e.one_line_note_he]),
          ]),
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [expoundersPillarDoc, graph, topicSubtab, q]);

  const expKeyFor = useCallback(
    (entry: (typeof searchExpounders)[number]): string => {
      if (expParams.groupBy === "book") return extractBookPrefix(entry.base_ref);
      if (expParams.groupBy === "multi_angle") return entry.angles.length >= 2 ? "multi" : "single";
      if (expParams.groupBy === "expounder_tier") {
        const hasPrimary = entry.angles.some((a) =>
          a.external_expounders.some((e) => e.relationship_tier === "primary_expounder"),
        );
        return hasPrimary ? "primary" : "parallel_only";
      }
      return String(resolveSourceTierBucket(entry.base_ref, entry.display_he));
    },
    [expParams.groupBy],
  );

  const expLabelFor = useCallback(
    (gid: string): string => {
      if (expParams.groupBy === "book") return gid;
      if (expParams.groupBy === "multi_angle") return dict.topicsMultiAngleLabels[gid] ?? gid;
      if (expParams.groupBy === "expounder_tier") return dict.topicsExpounderTierLabels[gid] ?? gid;
      return formatSourceTierLabel(Number(gid) as 1 | 2 | 3 | 4 | 5 | 6 | 7, uiLang);
    },
    [dict.topicsExpounderTierLabels, dict.topicsMultiAngleLabels, expParams.groupBy, uiLang],
  );

  const expOrder = useMemo<readonly string[]>(() => {
    if (expParams.groupBy === "multi_angle") return ["multi", "single"];
    if (expParams.groupBy === "expounder_tier") return ["primary", "parallel_only"];
    if (expParams.groupBy === "book") {
      const counts = new Map<string, number>();
      for (const e of searchExpounders) {
        const k = expKeyFor(e);
        counts.set(k, (counts.get(k) ?? 0) + 1);
      }
      return Array.from(counts.entries())
        .sort((a, b) => b[1] - a[1])
        .slice(0, 12)
        .map(([k]) => k);
    }
    return CHRONOLOGY_TIER_ORDER.map(String);
  }, [expKeyFor, expParams.groupBy, searchExpounders]);

  const expounderTierOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (topicSubtab !== "expounders") return [];
    const counts = new Map<string, number>();
    for (const entry of searchExpounders) {
      const k = expKeyFor(entry);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    return expOrder
      .map((gid) => ({ id: gid, label: expLabelFor(gid), count: counts.get(gid) ?? 0 }))
      .filter((opt) => opt.count > 0 || expParams.activeCat === opt.id);
  }, [expKeyFor, expLabelFor, expOrder, expParams.activeCat, searchExpounders, topicSubtab]);

  const groupedExpounders = useMemo(() => {
    if (topicSubtab !== "expounders") return [];
    const map = new Map<string, (typeof searchExpounders)[number][]>();
    for (const entry of searchExpounders) {
      const k = expKeyFor(entry);
      if (expParams.activeCat !== null && k !== expParams.activeCat) continue;
      if (!expOrder.includes(k)) continue;
      const list = map.get(k) ?? [];
      list.push(entry);
      map.set(k, list);
    }
    return expOrder
      .map((gid) => ({
        id: gid,
        label: expLabelFor(gid),
        items: sortItemsByMode(map.get(gid) ?? [], expParams.sortBy, {
          getCount: (e) => e.angles.reduce((acc, a) => acc + a.sm_occurrences.length, 0),
          getLabel: (e) => e.display_he,
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [expKeyFor, expLabelFor, expOrder, expParams.activeCat, expParams.sortBy, searchExpounders, topicSubtab]);

  const expounderSectionIds = useMemo(
    () => groupedExpounders.map((g) => `exp-${expParams.groupBy}-${g.id}`),
    [expParams.groupBy, groupedExpounders],
  );
  const expounderCollapse = useCollapsibleCategories(
    expounderSectionIds,
    `graph-subtab-exp-${topicSubtab}-${expParams.groupBy}`,
  );

  if (graph === null) {
    if (topicSubtab === "bridges") {
      return (
        <>
          <CollapsibleTopicSection
            id="halacha-bridges"
            heading={dict.halachaBridgeGraphHeading}
            dir={dir}
            collapsed={bridgesCollapse.collapsedSections.has("halacha-bridges")}
            onToggle={bridgesCollapse.toggleSection}
          >
            <div className="loading-state" dir={dir}>
              {dict.loadingBridges}
            </div>
          </CollapsibleTopicSection>
          <CollapsibleTopicSection
            id="rare-pairs"
            heading={dict.rarePairBridgeHeading}
            dir={dir}
            collapsed={bridgesCollapse.collapsedSections.has("rare-pairs")}
            onToggle={bridgesCollapse.toggleSection}
            marginTop="1.4rem"
          >
            <div className="loading-state" dir={dir}>
              {dict.loadingBridges}
            </div>
          </CollapsibleTopicSection>
        </>
      );
    }
    const sectionId =
      topicSubtab === "meshalim"
        ? "meshalim"
        : topicSubtab === "expounders"
          ? "expounders"
          : "lineage";
    const sectionHeading =
      topicSubtab === "meshalim"
        ? dict.mashalIndexHeading
        : topicSubtab === "expounders"
          ? dict.expoundersGraphHeading
          : dict.lineageTriadHeading;
    return (
      <section data-topics-section={sectionId}>
        <h3 className="graph-section-heading topics-single-section-heading" dir={dir}>
          {sectionHeading}
        </h3>
        <div className="loading-state" dir={dir}>
          {dict.noGraphDataHint}
        </div>
      </section>
    );
  }

  if (topicSubtab === "expounders") {
    if (graph.citation_expounder_graph === undefined && hasExpoundersPillar && expoundersLoading) {
      return (
        <section data-topics-section="expounders">
          <div className="loading-state" dir={dir}>
            {dict.loadingCorpus}
          </div>
        </section>
      );
    }
    const isCompact = expParams.density === "compact";
    const activeFilterLabel =
      expParams.activeCat !== null
        ? expounderTierOptions.find((o) => o.id === expParams.activeCat)?.label ?? null
        : null;
    return (
      <section data-topics-section="expounders">
        <TopicsCategoryFilterBar
          uiLang={uiLang}
          ariaLabel={dict.sciteFilterByTierAria}
          totalCount={searchExpounders.length}
          options={expounderTierOptions}
          activeId={expParams.activeCat}
          onSelect={(id) => {
            expParams.setActiveCat(id);
            if (id !== null) expounderCollapse.expandSection(`exp-${expParams.groupBy}-${id}`);
          }}
          collapseState={expounderCollapse}
          groupOptions={[
            { id: "tier", label: dict.topicsGroupLabels["tier"] ?? "Tier" },
            { id: "book", label: dict.topicsGroupLabels["book"] ?? "Book" },
            { id: "multi_angle", label: dict.topicsGroupLabels["multi_angle"] ?? "Angles" },
            { id: "expounder_tier", label: dict.topicsGroupLabels["expounder_tier"] ?? "Type" },
          ]}
          activeGroupId={expParams.groupBy}
          onSelectGroup={expParams.setGroupBy}
          sortOptions={buildTopicsSortOptions(dict)}
          activeSort={expParams.sortBy}
          onSelectSort={expParams.setSortBy}
          density={expParams.density}
          onSelectDensity={expParams.setDensity}
          jumpSections={groupedExpounders.map((g) => ({
            id: `exp-${expParams.groupBy}-${g.id}`,
            label: g.label,
            count: g.items.length,
          }))}
          dataTestId="expounders"
        />

        {groupedExpounders.length === 0 ? (
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        ) : (
          groupedExpounders.map((group, gIdx) => {
            const secId = `exp-${expParams.groupBy}-${group.id}`;
            const hideHeader = shouldHideSingleMatchedHeader(
              groupedExpounders.length,
              activeFilterLabel,
              group.label,
            );
            return (
              <CollapsibleTopicSection
                key={secId}
                id={secId}
                heading={group.label}
                count={group.items.length}
                hideHeader={hideHeader}
                dir={dir}
                collapsed={expounderCollapse.collapsedSections.has(secId)}
                onToggle={expounderCollapse.toggleSection}
                marginTop={gIdx > 0 ? "1.1rem" : undefined}
              >
                <ProgressiveBatchList
                  key={`${q}\0${expParams.groupBy}\0${group.id}\0${expParams.sortBy}`}
                  items={group.items}
                  uiLang={uiLang}
                  initialCount={30}
                  stepCount={60}
                  renderItem={(entry) => {
                    const baseSnippetHe = lookupSourceSnippet(sourcesDoc, entry.base_ref);
                    const firstAngleId = entry.angles[0]?.angle_id;
                    const baseTopicNodeId =
                      firstAngleId !== undefined
                        ? `angle:${entry.base_ref}#${firstAngleId}`
                        : `source:${entry.base_ref}`;
                    const baseTopicHref =
                      actions.buildTopicNodeUrl?.(baseTopicNodeId) ??
                      `/topics/node?id=${encodeURIComponent(baseTopicNodeId)}`;
                    return (
                      <div key={entry.base_ref} className={`index-card${isCompact ? " is-compact" : ""}`}>
                        <div className="expounder-card-head" dir={dir}>
                          <button
                            type="button"
                            className="scite-source-chip-btn"
                            aria-haspopup="dialog"
                            title={dict.expoundersViewSnippetAria}
                            dir="rtl"
                            onClick={(e) => {
                              handleSourceChipClick(e, {
                                id: `exp-base:${entry.base_ref}`,
                                labelHe: entry.display_he,
                                sefariaRef: entry.base_ref,
                                fragmentHe: baseSnippetHe,
                                topicPageHref: baseTopicHref,
                              });
                            }}
                          >
                            {entry.display_he}
                          </button>
                          <a className="occ-chip filter-chip-btn expounder-graph-link" href={baseTopicHref} dir={dir}>
                            {dict.graphNodeOpenInGraph}
                          </a>
                        </div>
                        {!isCompact && baseSnippetHe !== undefined && (
                          <blockquote className="expounder-base-snippet" dir="rtl">
                            {baseSnippetHe}
                          </blockquote>
                        )}
                        {!isCompact && entry.angles.map((ang) => {
                          const angleNodeId = `angle:${entry.base_ref}#${ang.angle_id}`;
                          const angleHref =
                            actions.buildTopicNodeUrl?.(angleNodeId) ??
                            `/topics/node?id=${encodeURIComponent(angleNodeId)}`;
                          const firstOcc = ang.sm_occurrences[0];
                          return (
                            <div
                              key={ang.angle_id}
                              style={{
                                marginTop: "0.65rem",
                                borderTop: "1px solid var(--border-subtle)",
                                paddingTop: "0.5rem",
                              }}
                            >
                              <div className="expounder-angle-head" dir={dir}>
                                <a className="expounder-angle-link" href={angleHref} dir="rtl">
                                  {ang.angle_label_he}
                                </a>
                                <a className="subtle-btn expounder-angle-graph-btn" href={angleHref} dir={dir}>
                                  {dict.expoundersOpenAngleInGraph}
                                </a>
                              </div>
                              {ang.external_expounders.length > 0 && (
                                <div className="collective-witness-list" style={{ marginBottom: "0.45rem" }}>
                                  {ang.external_expounders.map((ex, i) => {
                                    const exSnippetHe = lookupSourceSnippet(sourcesDoc, ex.sefaria_ref);
                                    const expBadge =
                                      ex.relationship_tier === "primary_expounder"
                                        ? dict.expounderPrimaryBadge
                                        : dict.expounderParallelBadge;
                                    return (
                                      <button
                                        key={`${ex.sefaria_ref}-${String(i)}`}
                                        type="button"
                                        className="provider-pill is-interactive"
                                        aria-haspopup="dialog"
                                        dir={dir}
                                        onClick={(e) => {
                                          handleSourceChipClick(e, {
                                            id: `exp-ext:${entry.base_ref}:${ang.angle_id}:${ex.sefaria_ref}`,
                                            labelHe: ex.display_he,
                                            authorNameHe: ex.display_he,
                                            badgeLabel: expBadge,
                                            sefariaRef: ex.sefaria_ref,
                                            externalUrl: ex.sefaria_url,
                                            fragmentHe: exSnippetHe,
                                            biurNoteHe: ex.one_line_note_he,
                                            topicPageHref: angleHref,
                                            expounderContext:
                                              firstOcc !== undefined
                                                ? {
                                                    maamarId: firstOcc.maamar_id,
                                                    citationId: firstOcc.citation_id,
                                                    expounderRef: ex.sefaria_ref,
                                                  }
                                                : undefined,
                                          });
                                        }}
                                      >
                                        <span className="expounder-pill-head">
                                          <strong dir="rtl">{ex.display_he}</strong>
                                          <span className="seg-role-tag" style={{ marginInlineStart: "0.35rem" }}>
                                            {expBadge}
                                          </span>
                                          {ex.one_line_note_he ? <span> · {ex.one_line_note_he}</span> : null}
                                        </span>
                                        {exSnippetHe !== undefined && (
                                          <span className="expounder-pill-snippet" dir="rtl">
                                            {exSnippetHe}
                                          </span>
                                        )}
                                      </button>
                                    );
                                  })}
                                </div>
                              )}
                              <div className="locus-chips">
                                {ang.sm_occurrences.map((occ, idx) => {
                                  const te = tocById[occ.maamar_id];
                                  const secLbl = formatOccSectionLabel(uiLang, te, occ.parsha_id, occ.maamar_id);
                                  const yrLbl =
                                    te !== undefined
                                      ? yearDisplayUi(uiLang, te.year_he ?? occ.year_he ?? "", te.year_numeric)
                                      : formatHebrewYearDisplay(occ.year_he ?? "");
                                  const href =
                                    actions.buildMaamarUrl?.(occ.maamar_id, { seg: occ.seg_index }) ??
                                    `/maamar/${occ.maamar_id}/${String(occ.seg_index)}`;
                                  const chipMeta = `${secLbl} · ${yrLbl}`;
                                  return (
                                    <a
                                      key={`${occ.maamar_id}-${String(occ.seg_index)}-${String(idx)}`}
                                      className="locus-chip"
                                      href={href}
                                      aria-haspopup="dialog"
                                      onClick={(e) => {
                                        handleMaamarChipClick(e, {
                                          id: `exp-occ:${entry.base_ref}:${occ.maamar_id}:${String(occ.seg_index)}`,
                                          maamarId: occ.maamar_id,
                                          labelHe: occ.title_he,
                                          subLabelHe: chipMeta,
                                          segIndex: occ.seg_index,
                                          href,
                                        });
                                      }}
                                    >
                                      <div className="chip-meta-en" dir={dir}>
                                        {chipMeta}
                                      </div>
                                      <div dir="rtl">{occ.title_he}</div>
                                    </a>
                                  );
                                })}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    );
                  }}
                />
              </CollapsibleTopicSection>
            );
          })
        )}
      </section>
    );
  }

  if (topicSubtab === "bridges") {
    const isCompact = bridgeParams.density === "compact";
    const activeFilterLabel =
      bridgeParams.activeCat !== null
        ? bridgeFilterOptions.find((o) => o.id === bridgeParams.activeCat)?.label ?? null
        : null;

    const renderBridgeCard = (item: (typeof clusters)[number]): ReactNode => {
      // Orthogonal tag rule: show work family when grouped by stream; show stream when grouped by work_family/parsha
      const streamKey = item.halacha_stream ?? "";
      const wfKey = item.halacha_work_family ?? "";
      const chipText =
        bridgeParams.groupBy === "stream"
          ? wfKey !== ""
            ? dict.halachaWorkFamilyLabels[wfKey] ?? wfKey
            : ""
          : streamKey !== ""
            ? streamLabelUi(uiLang, { intellectual_stream: streamKey })
            : "";

      return (
        <div key={item.bridge_id} className={`index-card${isCompact ? " is-compact" : ""}`}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "0.6rem",
              flexWrap: "wrap",
              marginBottom: isCompact ? "0.1rem" : "0.35rem",
            }}
          >
            <button
              type="button"
              className="scite-source-chip-btn"
              aria-haspopup="dialog"
              dir="rtl"
              onClick={(e) => {
                handleSourceChipClick(e, {
                  id: `bridge-src:${item.bridge_id}`,
                  labelHe: item.halacha_display_he ?? item.halacha_work_he ?? item.halacha_ref ?? "",
                  sefariaRef: item.halacha_ref,
                  topicPageHref:
                    actions.buildTopicNodeUrl?.(`halacha:${item.bridge_id}`) ??
                    `/topics/node?id=${encodeURIComponent(`halacha:${item.bridge_id}`)}`,
                });
              }}
            >
              {item.halacha_display_he ?? item.halacha_work_he ?? item.halacha_ref ?? ""}
            </button>
            {chipText !== "" && (
              <button
                type="button"
                className="occ-chip era filter-chip-btn"
                data-bridge-stream-filter={bridgeParams.groupBy === "stream" ? wfKey : streamKey}
                dir={dir}
                onClick={() => {
                  if (bridgeParams.groupBy === "stream" && wfKey !== "") {
                    bridgeParams.setGroupAndCat("work_family", wfKey);
                  } else if (streamKey !== "") {
                    bridgeParams.setGroupAndCat("stream", streamKey);
                  }
                }}
              >
                {chipText}
              </button>
            )}
          </div>
          <div className="locus-chips">
            {item.occurrences.map((occ, idx) => {
              const te = tocById[occ.maamar_id];
              const secLbl = formatOccSectionLabel(uiLang, te, occ.parsha_id, occ.maamar_id);
              const yrLbl =
                te !== undefined
                  ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                  : formatHebrewYearDisplay(occ.year_he ?? "");
              const href =
                actions.buildMaamarUrl?.(occ.maamar_id, { seg: occ.seg_index }) ??
                `/maamar/${occ.maamar_id}/${String(occ.seg_index)}`;
              const chipMeta = `${secLbl} · ${yrLbl}`;
              return (
                <a
                  key={`${item.bridge_id}-occ-${occ.maamar_id}-${String(idx)}`}
                  className="locus-chip"
                  href={href}
                  aria-haspopup="dialog"
                  onClick={(e) => {
                    handleMaamarChipClick(e, {
                      id: `bridge-occ:${item.bridge_id}:${occ.maamar_id}:${String(occ.seg_index)}`,
                      maamarId: occ.maamar_id,
                      labelHe: occ.title_he,
                      subLabelHe: chipMeta,
                      segIndex: occ.seg_index,
                      href,
                      fragmentHe: occ.synthesis_excerpt_he,
                    });
                  }}
                >
                  <div className="chip-meta-en" dir={dir}>
                    {chipMeta}
                  </div>
                  <div dir="rtl">{occ.title_he}</div>
                  {occ.synthesis_excerpt_he !== undefined &&
                    occ.synthesis_excerpt_he !== "" && (
                      <div className="text-muted-sm" dir="rtl">
                        {occ.synthesis_excerpt_he}
                      </div>
                    )}
                </a>
              );
            })}
          </div>
        </div>
      );
    };

    return (
      <>
        <TopicsCategoryFilterBar
          uiLang={uiLang}
          ariaLabel={dict.topicsFilterByCategoryAria}
          allLabel={dict.bridgesFilterAllStreams}
          totalCount={
            bridgeParams.groupBy === "stream"
              ? searchClusters.length + searchRarePairs.length
              : searchClusters.length
          }
          options={bridgeFilterOptions}
          activeId={bridgeParams.activeCat}
          onSelect={(id) => {
            bridgeParams.setActiveCat(id);
            if (bridgeParams.groupBy === "stream") {
              if (id === "rare_pairs") bridgesCollapse.expandSection("rare-pairs");
              else if (id !== null) bridgesCollapse.expandSection("halacha-bridges");
            } else if (id !== null) {
              bridgesCollapse.expandSection(`br-${bridgeParams.groupBy}-${id}`);
            }
          }}
          collapseState={bridgesCollapse}
          groupOptions={[
            { id: "stream", label: dict.topicsGroupLabels["stream"] ?? "Stream" },
            { id: "work_family", label: dict.topicsGroupLabels["work_family"] ?? "Work Family" },
            { id: "parsha", label: dict.topicsGroupLabels["parsha"] ?? "Parsha" },
          ]}
          activeGroupId={bridgeParams.groupBy}
          onSelectGroup={bridgeParams.setGroupBy}
          sortOptions={buildTopicsSortOptions(dict)}
          activeSort={bridgeParams.sortBy}
          onSelectSort={bridgeParams.setSortBy}
          density={bridgeParams.density}
          onSelectDensity={bridgeParams.setDensity}
          jumpSections={
            bridgeParams.groupBy !== "stream"
              ? altBridgeGroups.map((g) => ({
                  id: `br-${bridgeParams.groupBy}-${g.id}`,
                  label: g.label,
                  count: g.items.length,
                }))
              : undefined
          }
          dataTestId="bridges"
        />

        {bridgeParams.groupBy !== "stream" ? (
          altBridgeGroups.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            altBridgeGroups.map((group, gIdx) => {
              const secId = `br-${bridgeParams.groupBy}-${group.id}`;
              const hideHeader = shouldHideSingleMatchedHeader(
                altBridgeGroups.length,
                activeFilterLabel,
                group.label,
              );
              return (
                <CollapsibleTopicSection
                  key={secId}
                  id={secId}
                  heading={group.label}
                  count={group.items.length}
                  hideHeader={hideHeader}
                  dir={dir}
                  collapsed={bridgesCollapse.collapsedSections.has(secId)}
                  onToggle={bridgesCollapse.toggleSection}
                  marginTop={gIdx > 0 ? "1.1rem" : undefined}
                >
                  {group.items.map(renderBridgeCard)}
                </CollapsibleTopicSection>
              );
            })
          )
        ) : (
          <>
            {showHalachaSection && (
              <CollapsibleTopicSection
                id="halacha-bridges"
                heading={dict.halachaBridgeGraphHeading}
                count={clusters.length}
                dir={dir}
                collapsed={bridgesCollapse.collapsedSections.has("halacha-bridges")}
                onToggle={bridgesCollapse.toggleSection}
              >
                {clusters.length === 0 ? (
                  <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
                    {dict.noTopicsFound}
                  </p>
                ) : (
                  clusters.map(renderBridgeCard)
                )}
              </CollapsibleTopicSection>
            )}

            {showRarePairsSection && (
              <CollapsibleTopicSection
                id="rare-pairs"
                heading={dict.rarePairBridgeHeading}
                count={rarePairs.length}
                dir={dir}
                collapsed={bridgesCollapse.collapsedSections.has("rare-pairs")}
                onToggle={bridgesCollapse.toggleSection}
                marginTop={showHalachaSection ? "1.4rem" : undefined}
              >
                {rarePairs.length === 0 ? (
                  <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
                    {dict.noTopicsFound}
                  </p>
                ) : (
                  rarePairs.map((rp) => {
                    const rarity = classifyIdfRarityBucket(rp.pair_idf_score);
                    return (
                      <div key={rp.bridge_id} className={`index-card${isCompact ? " is-compact" : ""}`}>
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: "0.6rem",
                            flexWrap: "wrap",
                            marginBottom: isCompact ? "0.1rem" : "0.35rem",
                          }}
                        >
                          <div className="rare-pair-head-refs" dir="rtl">
                            <button
                              type="button"
                              className="inline-source-chip-btn"
                              aria-haspopup="dialog"
                              dir="rtl"
                              onClick={(e) => {
                                handleSourceChipClick(e, {
                                  id: `rp-a:${rp.bridge_id}:${rp.ref_a ?? ""}`,
                                  labelHe: rp.display_a_he ?? rp.ref_a ?? "",
                                  sefariaRef: rp.ref_a,
                                });
                              }}
                            >
                              {rp.display_a_he ?? rp.ref_a ?? ""}
                            </button>
                            {" ⇄ "}
                            <button
                              type="button"
                              className="inline-source-chip-btn"
                              aria-haspopup="dialog"
                              dir="rtl"
                              onClick={(e) => {
                                handleSourceChipClick(e, {
                                  id: `rp-b:${rp.bridge_id}:${rp.ref_b ?? ""}`,
                                  labelHe: rp.display_b_he ?? rp.ref_b ?? "",
                                  sefariaRef: rp.ref_b,
                                });
                              }}
                            >
                              {rp.display_b_he ?? rp.ref_b ?? ""}
                            </button>
                          </div>
                          {rp.pair_idf_score !== undefined && (
                            <span
                              className="occ-chip era"
                              title={dict.topicsIdfRarityLabels[rarity] ?? ""}
                              dir="ltr"
                            >
                              IDF {rp.pair_idf_score.toFixed(2)}
                            </span>
                          )}
                        </div>
                        <div className="locus-chips">
                          {rp.maamar_occurrences.map((occ, idx) => {
                            const te = tocById[occ.maamar_id];
                            const secLbl = formatOccSectionLabel(uiLang, te, occ.parsha_id, occ.maamar_id);
                            const yrLbl =
                              te !== undefined
                                ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                                : formatHebrewYearDisplay(occ.year_he ?? "");
                            const href =
                              actions.buildMaamarUrl?.(occ.maamar_id, {
                                seg: occ.seg_index_a ?? occ.seg_index_b ?? null,
                              }) ?? `/maamar/${occ.maamar_id}`;
                            const chipMeta = `${secLbl} · ${yrLbl}`;
                            return (
                              <a
                                key={`${rp.bridge_id}-occ-${occ.maamar_id}-${String(idx)}`}
                                className="locus-chip"
                                href={href}
                                aria-haspopup="dialog"
                                onClick={(e) => {
                                  handleMaamarChipClick(e, {
                                    id: `rp-occ:${rp.bridge_id}:${occ.maamar_id}`,
                                    maamarId: occ.maamar_id,
                                    labelHe: occ.title_he,
                                    subLabelHe: chipMeta,
                                    segIndex: occ.seg_index_a ?? occ.seg_index_b ?? null,
                                    href,
                                  });
                                }}
                              >
                                <div className="chip-meta-en" dir={dir}>
                                  {chipMeta}
                                </div>
                                <div dir="rtl">{occ.title_he}</div>
                              </a>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })
                )}
              </CollapsibleTopicSection>
            )}
          </>
        )}
      </>
    );
  }

  if (topicSubtab === "meshalim") {
    const isCompact = mashalParams.density === "compact";
    const activeFilterLabel =
      mashalParams.activeCat !== null
        ? mashalFilterOptions.find((o) => o.id === mashalParams.activeCat)?.label ?? null
        : null;
    return (
      <section data-topics-section="meshalim">
        <h3 className="graph-section-heading topics-single-section-heading" dir={dir}>
          {`${dict.mashalIndexHeading} (${String(searchMeshalim.length)})`}
        </h3>
        <TopicsCategoryFilterBar
          uiLang={uiLang}
          ariaLabel={dict.topicsFilterByCategoryAria}
          totalCount={searchMeshalim.length}
          options={mashalFilterOptions}
          activeId={mashalParams.activeCat}
          onSelect={(id) => {
            mashalParams.setActiveCat(id);
            if (id !== null) meshalimCollapse.expandSection(`mashal-${mashalParams.groupBy}-${id}`);
          }}
          collapseState={meshalimCollapse}
          groupOptions={[
            { id: "imagery", label: dict.topicsGroupLabels["imagery"] ?? "Imagery" },
            { id: "nimshal", label: dict.topicsGroupLabels["nimshal"] ?? "Nimshal" },
            { id: "parsha", label: dict.topicsGroupLabels["parsha"] ?? "Parsha" },
            { id: "frequency", label: dict.topicsGroupLabels["frequency"] ?? "Frequency" },
          ]}
          activeGroupId={mashalParams.groupBy}
          onSelectGroup={mashalParams.setGroupBy}
          sortOptions={buildTopicsSortOptions(dict)}
          activeSort={mashalParams.sortBy}
          onSelectSort={mashalParams.setSortBy}
          density={mashalParams.density}
          onSelectDensity={mashalParams.setDensity}
          jumpSections={groupedMeshalim.map((g) => ({
            id: `mashal-${mashalParams.groupBy}-${g.id}`,
            label: g.label,
            count: g.items.length,
          }))}
          dataTestId="meshalim"
        />

        {groupedMeshalim.length === 0 ? (
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        ) : (
          groupedMeshalim.map((group, gIdx) => {
            const secId = `mashal-${mashalParams.groupBy}-${group.id}`;
            const hideHeader = shouldHideSingleMatchedHeader(
              groupedMeshalim.length,
              activeFilterLabel,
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
                collapsed={meshalimCollapse.collapsedSections.has(secId)}
                onToggle={meshalimCollapse.toggleSection}
                marginTop={gIdx > 0 ? "1.1rem" : undefined}
              >
                {group.items.map((item) => {
                  const nimshalLbl =
                    mashalParams.groupBy !== "nimshal" && item.nimshal_facet_id !== undefined
                      ? uiLang === "en"
                        ? FACET_LABELS_EN[item.nimshal_facet_id] ?? ""
                        : FACET_LABELS_HE[item.nimshal_facet_id] ?? ""
                      : "";
                  return (
                    <div key={item.mashal_id} className={`index-card${isCompact ? " is-compact" : ""}`}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                        <h4 dir="rtl">{item.title_he}</h4>
                        {nimshalLbl !== "" && (
                          <span className="occ-chip era" dir={dir}>
                            {nimshalLbl}
                          </span>
                        )}
                      </div>
                      {!isCompact && (item.keywords_he?.length ?? 0) > 0 && (
                        <div className="locus-chips" style={{ marginBottom: "0.55rem" }}>
                          {(item.keywords_he ?? []).slice(0, 8).map((kw) => {
                            const isActiveTag = q !== "" && q === kw.trim().toLowerCase();
                            return (
                              <button
                                key={kw}
                                type="button"
                                className={`occ-chip filter-chip-btn${isActiveTag ? " active" : ""}`}
                                aria-pressed={isActiveTag}
                                data-mashal-tag-filter={kw}
                                dir="rtl"
                                onClick={() => {
                                  actions.setTopicQuery?.(isActiveTag ? "" : kw, true);
                                }}
                              >
                                {kw}
                              </button>
                            );
                          })}
                        </div>
                      )}
                      <div className="locus-chips">
                        {item.occurrences.map((occ, idx) => {
                          const te = tocById[occ.maamar_id];
                          const secLbl = formatOccSectionLabel(uiLang, te, occ.parsha_id, occ.maamar_id);
                          const yrLbl =
                            te !== undefined
                              ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                              : formatHebrewYearDisplay(occ.year_he ?? "");
                          const href =
                            actions.buildMaamarUrl?.(occ.maamar_id, { seg: occ.seg_index }) ??
                            `/maamar/${occ.maamar_id}/${String(occ.seg_index)}`;
                          const chipMeta = `${secLbl} · ${yrLbl}`;
                          return (
                            <a
                              key={`${item.mashal_id}-occ-${occ.maamar_id}-${String(idx)}`}
                              className="locus-chip"
                              href={href}
                              aria-haspopup="dialog"
                              onClick={(e) => {
                                handleMaamarChipClick(e, {
                                  id: `mashal-occ:${item.mashal_id}:${occ.maamar_id}:${String(occ.seg_index)}`,
                                  maamarId: occ.maamar_id,
                                  labelHe: occ.title_he,
                                  subLabelHe: chipMeta,
                                  segIndex: occ.seg_index,
                                  href,
                                  fragmentHe: occ.excerpt_he,
                                });
                              }}
                            >
                              <div className="chip-meta-en" dir={dir}>
                                {chipMeta}
                              </div>
                              <div dir="rtl">{occ.title_he}</div>
                              {occ.excerpt_he !== undefined && occ.excerpt_he !== "" && (
                                <div className="text-muted-sm" dir="rtl">
                                  {occ.excerpt_he}
                                </div>
                              )}
                            </a>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </CollapsibleTopicSection>
            );
          })
        )}
      </section>
    );
  }

  // lineage
  const activeFilterLabel =
    lineageParams.activeCat !== null
      ? lineageFilterOptions.find((o) => o.id === lineageParams.activeCat)?.label ?? null
      : null;

  return (
    <section data-topics-section="lineage">
      <h3 className="graph-section-heading topics-single-section-heading" dir={dir}>
        {`${dict.lineageTriadHeading} (${String(searchTriads.length)})`}
      </h3>
      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={dict.topicsFilterByCategoryAria}
        allLabel={dict.bridgesFilterAllStreams}
        totalCount={searchTriads.length}
        options={lineageFilterOptions}
        activeId={lineageParams.activeCat}
        onSelect={(id) => {
          lineageParams.setActiveCat(id);
          if (id !== null) lineageCollapse.expandSection(`lineage-${lineageParams.groupBy}-${id}`);
        }}
        collapseState={lineageCollapse}
        groupOptions={[
          { id: "stream", label: dict.topicsGroupLabels["stream"] ?? "Stream" },
          { id: "parsha", label: dict.topicsGroupLabels["parsha"] ?? "Parsha" },
          { id: "era", label: dict.topicsGroupLabels["era"] ?? "Era" },
        ]}
        activeGroupId={lineageParams.groupBy}
        onSelectGroup={lineageParams.setGroupBy}
        sortOptions={buildTopicsSortOptions(dict, true)}
        activeSort={lineageParams.sortBy}
        onSelectSort={lineageParams.setSortBy}
        jumpSections={groupedTriads.map((g) => ({
          id: `lineage-${lineageParams.groupBy}-${g.id}`,
          label: g.label,
          count: g.items.length,
        }))}
        dataTestId="lineage"
      />

      {groupedTriads.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noTopicsFound}
        </p>
      ) : (
        groupedTriads.map((group, gIdx) => {
          const secId = `lineage-${lineageParams.groupBy}-${group.id}`;
          const hideHeader = shouldHideSingleMatchedHeader(
            groupedTriads.length,
            activeFilterLabel,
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
              collapsed={lineageCollapse.collapsedSections.has(secId)}
              onToggle={lineageCollapse.toggleSection}
              marginTop={gIdx > 0 ? "1.1rem" : undefined}
            >
              {group.items.map((trd) => {
                const te = tocById[trd.maamar_id];
                const secLbl = formatOccSectionLabel(uiLang, te, trd.parsha_id, trd.maamar_id);
                const yrLbl =
                  te !== undefined
                    ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                    : formatHebrewYearDisplay(trd.year_he ?? "");
                const targetHref =
                  actions.buildMaamarUrl?.(trd.maamar_id) ?? `/maamar/${trd.maamar_id}`;
                return (
                  <div key={trd.triad_id} className="triad-diagram">
                    <div className="triad-diagram-title" dir="rtl">
                      {trd.title_he}
                    </div>
                    <div className="triad-flow" dir={dir}>
                      {(trd.root_nodes ?? []).map((rn, idx) => (
                        <div
                          key={`${trd.triad_id}-r-${String(idx)}`}
                          className={`triad-tier-box${rn.source_text_available === false ? " is-unavailable" : ""}`}
                        >
                          <div className="chip-meta-en" dir={dir}>
                            {dict.triadRootLabel}
                          </div>
                          <div dir="rtl" style={{ fontWeight: 700 }}>
                            {rn.sefaria_ref !== undefined && rn.sefaria_ref !== "" ? (
                              <button
                                type="button"
                                className="inline-source-chip-btn"
                                aria-haspopup="dialog"
                                dir="rtl"
                                onClick={(e) => {
                                  handleSourceChipClick(e, {
                                    id: `triad-rn:${trd.triad_id}:${rn.sefaria_ref ?? String(idx)}`,
                                    labelHe: rn.display_ref_he ?? seferTitleUi(rn.target_sefer_he ?? ""),
                                    authorNameHe: rn.author_he,
                                    sefariaRef: rn.sefaria_ref,
                                    biurNoteHe: rn.one_line_note_he,
                                  });
                                }}
                              >
                                {seferTitleUi(rn.target_sefer_he ?? "")}
                              </button>
                            ) : (
                              <AuthorNameButton
                                text={seferTitleUi(rn.target_sefer_he ?? "")}
                                matchText={rn.target_sefer_he ?? ""}
                                kind="Work"
                                workLabelHe={rn.target_sefer_he}
                                sefariaRef={rn.sefaria_ref}
                                noteHe={rn.one_line_note_he}
                                uiLang={uiLang}
                                dir="rtl"
                              />
                            )}
                          </div>
                          {rn.author_he !== undefined && rn.author_he !== "" && (
                            <div className="text-muted-sm" dir={dir}>
                              <AuthorNameButton
                                text={authorNameUi(uiLang, rn.author_he)}
                                matchText={rn.author_he}
                                kind="Author"
                                workLabelHe={rn.target_sefer_he}
                                sefariaRef={rn.sefaria_ref}
                                noteHe={rn.one_line_note_he}
                                uiLang={uiLang}
                                dir="auto"
                              />
                            </div>
                          )}
                          {rn.display_ref_he !== undefined && rn.display_ref_he !== "" && (
                            <div className="text-muted-sm" dir="rtl">
                              {rn.display_ref_he}
                            </div>
                          )}
                        </div>
                      ))}

                      <span className="triad-arrow" aria-hidden="true">
                        <ArrowEndIcon size={16} />
                      </span>

                      {(trd.avnei_nezer_nodes ?? []).length > 0 ? (
                        (trd.avnei_nezer_nodes ?? []).map((an, idx) => (
                          <div
                            key={`${trd.triad_id}-an-${String(idx)}`}
                            className={`triad-tier-box${an.source_text_available === false ? " is-unavailable" : ""}`}
                          >
                            <div className="chip-meta-en" dir={dir}>
                              <MasterNameButton
                                text={dict.triadAvneiNezerLabel}
                                matchText="אבני נזר"
                                uiLang={uiLang}
                                dir={dir}
                              />
                            </div>
                            <div dir="rtl" style={{ fontWeight: 700 }}>
                              {an.sefaria_ref !== undefined && an.sefaria_ref !== "" ? (
                                <button
                                  type="button"
                                  className="inline-source-chip-btn"
                                  aria-haspopup="dialog"
                                  dir="rtl"
                                  onClick={(e) => {
                                    handleSourceChipClick(e, {
                                      id: `triad-an:${trd.triad_id}:${an.sefaria_ref ?? String(idx)}`,
                                      labelHe: an.display_ref_he ?? seferTitleUi(an.target_sefer_he ?? ""),
                                      authorNameHe: "אבני נזר",
                                      sefariaRef: an.sefaria_ref,
                                      biurNoteHe: an.one_line_note_he,
                                    });
                                  }}
                                >
                                  {seferTitleUi(an.target_sefer_he ?? "")}
                                </button>
                              ) : (
                                <AuthorNameButton
                                  text={seferTitleUi(an.target_sefer_he ?? "")}
                                  matchText={an.target_sefer_he ?? ""}
                                  kind="Work"
                                  workLabelHe={an.target_sefer_he}
                                  sefariaRef={an.sefaria_ref}
                                  noteHe={an.one_line_note_he}
                                  uiLang={uiLang}
                                  dir="rtl"
                                />
                              )}
                            </div>
                            {an.display_ref_he !== undefined &&
                              an.display_ref_he !== "" && (
                                <div className="text-muted-sm" dir="rtl">
                                  {an.display_ref_he}
                                </div>
                              )}
                          </div>
                        ))
                      ) : (
                        <div className="triad-tier-box is-unavailable">
                          <div className="chip-meta-en" dir={dir}>
                            <MasterNameButton
                              text={dict.triadAvneiNezerLabel}
                              matchText="אבני נזר"
                              uiLang={uiLang}
                              dir={dir}
                            />
                          </div>
                          <div className="text-muted-sm" dir={dir}>
                            —
                          </div>
                        </div>
                      )}

                      <span className="triad-arrow" aria-hidden="true">
                        <ArrowEndIcon size={16} />
                      </span>

                      <div className="triad-tier-box is-target">
                        <div className="chip-meta-en" dir={dir}>
                          <MasterNameButton
                            text={dict.triadTargetLabel}
                            matchText="שם משמואל"
                            uiLang={uiLang}
                            dir={dir}
                          />
                          {` · ${secLbl} · ${yrLbl}`}
                        </div>
                        <a
                          href={targetHref}
                          style={{ textDecoration: "none", color: "inherit", fontWeight: 700 }}
                          dir="rtl"
                        >
                          {trd.title_he}
                        </a>
                      </div>
                    </div>
                    {trd.synthesis_summary_he !== undefined &&
                      trd.synthesis_summary_he !== "" && (
                        <p
                          className="glossary-def"
                          dir="rtl"
                          style={{ marginTop: "0.6rem", marginBottom: 0 }}
                        >
                          {trd.synthesis_summary_he}
                        </p>
                      )}
                  </div>
                );
              })}
            </CollapsibleTopicSection>
          );
        })
      )}
    </section>
  );
});

interface TopicsMotifsTabProps {
  readonly collectiveMotifs: CollectiveMotifsDocument | null;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly q: string;
  readonly actions: Partial<AppBridgeActions>;
}

const TopicsMotifsTab = memo(function TopicsMotifsTab({
  collectiveMotifs,
  tocById,
  uiLang,
  q,
  actions,
}: TopicsMotifsTabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const params = useTopicsViewParams("cue_family", MOTIFS_GROUP_IDS);

  const searchFiltered = useMemo(() => {
    if (collectiveMotifs === null) return [];
    if (q === "") return collectiveMotifs.motifs;
    return collectiveMotifs.motifs.filter((m) =>
      matchesQuery(
        [
          m.title_he,
          m.base_locus_he ?? "",
          m.base_locus_ref ?? "",
          ...m.witnesses.flatMap((w) => [
            w.display_ref_he ?? "",
            w.work_he,
            w.note_he ?? "",
            w.canonical_excerpt_he ?? "",
          ]),
          ...m.occurrences.flatMap((o) => [
            o.anchor_exact_he ?? "",
            o.cue_he ?? "",
            tocById[o.maamar_id]?.header_he ?? "",
          ]),
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [collectiveMotifs, tocById, q]);

  const motifKeyFor = useCallback(
    (m: (typeof searchFiltered)[number]): string => {
      if (params.groupBy === "witness_stream") {
        return dominantValue(m.witnesses.map((w) => w.stream ?? ""), "other");
      }
      if (params.groupBy === "parsha") {
        return dominantValue(m.occurrences.map((o) => o.section_id), "other");
      }
      if (params.groupBy === "witness_count") {
        if (m.witnesses.length >= 3) return "three_plus";
        if (m.witnesses.length === 2) return "two";
        return "one";
      }
      return m.cue_family ?? "seforim_general";
    },
    [params.groupBy],
  );

  const motifLabelFor = useCallback(
    (gid: string): string => {
      if (params.groupBy === "witness_stream") {
        return streamLabelUi(uiLang, { intellectual_stream: gid });
      }
      if (params.groupBy === "parsha") return sectionTitleUi(uiLang, gid, "");
      if (params.groupBy === "witness_count") return dict.topicsWitnessCountLabels[gid] ?? gid;
      return dict.motifCueFamilyLabels[gid] ?? gid;
    },
    [dict.motifCueFamilyLabels, dict.topicsWitnessCountLabels, params.groupBy, uiLang],
  );

  const filterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const m of searchFiltered) {
      const k = motifKeyFor(m);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    const order =
      params.groupBy === "cue_family"
        ? [...MOTIF_CUE_FAMILY_ORDER, ...Array.from(counts.keys()).filter((k) => !MOTIF_CUE_FAMILY_ORDER.includes(k))]
        : params.groupBy === "witness_count"
          ? ["three_plus", "two", "one"]
          : Array.from(counts.keys()).sort((a, b) => (counts.get(b) ?? 0) - (counts.get(a) ?? 0));
    return order
      .map((gid) => ({ id: gid, label: motifLabelFor(gid), count: counts.get(gid) ?? 0 }))
      .filter((opt) => opt.count > 0 || params.activeCat === opt.id);
  }, [motifKeyFor, motifLabelFor, params.activeCat, params.groupBy, searchFiltered]);

  const grouped = useMemo(() => {
    const map = new Map<string, (typeof searchFiltered)[number][]>();
    for (const m of searchFiltered) {
      const k = motifKeyFor(m);
      if (params.activeCat !== null && k !== params.activeCat) continue;
      const list = map.get(k) ?? [];
      list.push(m);
      map.set(k, list);
    }
    return filterOptions
      .map((o) => ({
        id: o.id,
        label: o.label,
        items: sortItemsByMode(map.get(o.id) ?? [], params.sortBy, {
          getCount: (m) => m.witnesses.length,
          getLabel: (m) => m.title_he,
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [filterOptions, motifKeyFor, params.activeCat, params.sortBy, searchFiltered]);

  const sectionIds = useMemo(
    () => grouped.map((g) => `motif-${params.groupBy}-${g.id}`),
    [grouped, params.groupBy],
  );
  const collapseState = useCollapsibleCategories(sectionIds, `motifs-${params.groupBy}`);

  if (collectiveMotifs === null) {
    return (
      <section data-topics-section="motifs">
        <div className="loading-state" dir={dir}>
          {dict.noGraphDataHint}
        </div>
      </section>
    );
  }

  const isCompact = params.density === "compact";
  const activeFilterLabel =
    params.activeCat !== null
      ? filterOptions.find((o) => o.id === params.activeCat)?.label ?? null
      : null;

  return (
    <section data-topics-section="motifs">
      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={dict.topicsFilterByCategoryAria}
        totalCount={searchFiltered.length}
        options={filterOptions}
        activeId={params.activeCat}
        onSelect={(id) => {
          params.setActiveCat(id);
          if (id !== null) collapseState.expandSection(`motif-${params.groupBy}-${id}`);
        }}
        collapseState={collapseState}
        groupOptions={[
          { id: "cue_family", label: dict.topicsGroupLabels["cue_family"] ?? "Cue Family" },
          { id: "witness_stream", label: dict.topicsGroupLabels["witness_stream"] ?? "Stream" },
          { id: "parsha", label: dict.topicsGroupLabels["parsha"] ?? "Parsha" },
          { id: "witness_count", label: dict.topicsGroupLabels["witness_count"] ?? "Witnesses" },
        ]}
        activeGroupId={params.groupBy}
        onSelectGroup={params.setGroupBy}
        sortOptions={buildTopicsSortOptions(dict)}
        activeSort={params.sortBy}
        onSelectSort={params.setSortBy}
        density={params.density}
        onSelectDensity={params.setDensity}
        jumpSections={grouped.map((g) => ({
          id: `motif-${params.groupBy}-${g.id}`,
          label: g.label,
          count: g.items.length,
        }))}
        dataTestId="motifs"
      />

      {grouped.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noMotifsFound}
        </p>
      ) : (
        grouped.map((group, gIdx) => {
          const secId = `motif-${params.groupBy}-${group.id}`;
          const hideHeader = shouldHideSingleMatchedHeader(
            grouped.length,
            activeFilterLabel,
            group.label,
          );
          return (
            <CollapsibleTopicSection
              key={secId}
              id={secId}
              heading={group.label}
              count={group.items.length}
              hideHeader={hideHeader}
              dir={dir}
              collapsed={collapseState.collapsedSections.has(secId)}
              onToggle={collapseState.toggleSection}
              marginTop={gIdx > 0 ? "1.1rem" : undefined}
            >
              {group.items.map((motif) => (
                <div key={motif.motif_id} className={`index-card${isCompact ? " is-compact" : ""}`}>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.5rem",
                      flexWrap: "wrap",
                      marginBottom: isCompact ? "0.15rem" : "0.45rem",
                    }}
                  >
                    <h3 dir="rtl">{motif.title_he}</h3>
                    {params.groupBy !== "witness_count" && (
                      <span className="occ-chip era" dir={dir}>
                        {dict.witnessCountChip(motif.witnesses.length)}
                      </span>
                    )}
                  </div>

                  {!isCompact && motif.witnesses.length > 0 && (
                    <div
                      className="collective-witness-list"
                      style={{ marginBottom: "0.75rem" }}
                    >
                      {motif.witnesses.map((w, idx) => {
                        const relKey = w.relation_to_primary;
                        const relLabel =
                          relKey !== undefined && relKey in dict.motifRelations
                            ? dict.motifRelations[
                                relKey as keyof typeof dict.motifRelations
                              ]
                            : REL_LABELS[uiLang][relKey ?? ""] ?? "";
                        const safeUrl = safeHttpUrl(w.source_url ?? w.sefaria_url);
                        return (
                          <div
                            key={`${motif.motif_id}-w-${String(idx)}`}
                            className={`collective-witness-card${w.is_primary === true ? " is-primary" : ""}`}
                          >
                            <div className="collective-witness-head">
                              <span className="collective-witness-ref" dir="rtl">
                                {w.sefaria_ref !== undefined && w.sefaria_ref !== "" ? (
                                  <button
                                    type="button"
                                    className="inline-source-chip-btn"
                                    aria-haspopup="dialog"
                                    dir="rtl"
                                    onClick={(e) => {
                                      handleSourceChipClick(e, {
                                        id: `motif-w:${motif.motif_id}:${w.sefaria_ref ?? String(idx)}`,
                                        labelHe: formatRefUi(w.sefaria_ref, w.display_ref_he),
                                        sefariaRef: w.sefaria_ref,
                                        externalUrl: safeUrl !== "" ? safeUrl : undefined,
                                        provider: w.source_provider,
                                        fragmentHe: w.canonical_excerpt_he,
                                        quoteSpans: w.quote_spans,
                                        biurNoteHe: w.note_he,
                                      });
                                    }}
                                  >
                                    {formatRefUi(w.sefaria_ref, w.display_ref_he)}
                                  </button>
                                ) : (
                                  formatRefUi(w.sefaria_ref, w.display_ref_he)
                                )}
                              </span>
                              <span className="collective-witness-meta">
                                {relLabel !== "" && (
                                  <span className="occ-chip" dir={dir}>
                                    {relLabel}
                                  </span>
                                )}
                                {safeUrl !== "" && (
                                  <a
                                    className="sefaria-ext-link"
                                    href={safeUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    dir={dir}
                                  >
                                    {openExternalSourceLabelUi(uiLang, w.source_provider, safeUrl, true)}
                                  </a>
                                )}
                              </span>
                            </div>
                            {w.note_he !== undefined && w.note_he !== "" && (
                              <p className="collective-witness-note" dir="rtl">
                                {w.note_he}
                              </p>
                            )}
                            {w.canonical_excerpt_he !== undefined &&
                              w.canonical_excerpt_he !== "" && (
                                <details className="collective-witness-details">
                                  <summary dir={dir}>{dict.showExcerptLabel}</summary>
                                  <div
                                    className="collective-witness-excerpt"
                                    dir="rtl"
                                  >
                                    <HighlightedExcerpt
                                      text={w.canonical_excerpt_he}
                                      quoteSpans={w.quote_spans}
                                    />
                                  </div>
                                </details>
                              )}
                          </div>
                        );
                      })}
                    </div>
                  )}

                  <div className="locus-chips">
                    {motif.occurrences.map((occ, idx) => {
                      const te = tocById[occ.maamar_id];
                      const secLbl = formatOccSectionLabel(uiLang, te, undefined, occ.maamar_id);
                      const yrLbl =
                        te !== undefined
                          ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                          : "";
                      const href =
                        actions.buildMaamarUrl?.(occ.maamar_id, { seg: occ.seg_index }) ??
                        `/maamar/${occ.maamar_id}/${String(occ.seg_index)}`;
                      const chipMeta = yrLbl !== "" ? `${secLbl} · ${yrLbl}` : secLbl;
                      const chipLabel = occ.anchor_exact_he ?? te?.header_he ?? secLbl;
                      return (
                        <a
                          key={`${motif.motif_id}-occ-${occ.maamar_id}-${String(idx)}`}
                          className="locus-chip"
                          href={href}
                          aria-haspopup="dialog"
                          onClick={(e) => {
                            handleMaamarChipClick(e, {
                              id: `motif-occ:${motif.motif_id}:${occ.maamar_id}:${String(occ.seg_index)}`,
                              maamarId: occ.maamar_id,
                              labelHe: te?.header_he ?? chipLabel,
                              subLabelHe: chipMeta,
                              segIndex: occ.seg_index,
                              href,
                              fragmentHe: occ.anchor_exact_he,
                            });
                          }}
                        >
                          <div className="chip-meta-en" dir={dir}>
                            {chipMeta}
                          </div>
                          <div dir="rtl">
                            {chipLabel}
                          </div>
                        </a>
                      );
                    })}
                  </div>
                </div>
              ))}
            </CollapsibleTopicSection>
          );
        })
      )}
    </section>
  );
});

export const TopicsView = memo(function TopicsView(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const topics = useAppSelector((s) => s.topics);
  const graph = useAppSelector((s) => s.graph);
  const collectiveMotifs = useAppSelector((s) => s.collectiveMotifs);
  const flatTocList = useAppSelector((s) => s.flatTocList);
  const tocById = useAppSelector((s) => s.tocById);
  const maamarCache = useAppSelector((s) => s.maamarCache);
  const topicSubtab = useAppSelector((s) => s.topicSubtab);
  const topicNodeId = useAppSelector((s) => s.topicNodeId);
  const topicNodeFromMaamarId = useAppSelector((s) => s.topicNodeFromMaamarId);
  const topicQuery = useAppSelector((s) => s.topicQuery);

  const deferredQuery = useDeferredValue(topicQuery);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const rawTrimmedQuery = topicQuery.trim();
  const isCrossYearSlugQuery = /^cy-[a-z0-9_-]+$/i.test(rawTrimmedQuery);
  const effectiveSearchInput = isCrossYearSlugQuery ? "" : topicQuery;
  const q = isCrossYearSlugQuery ? "" : deferredQuery.trim().toLowerCase();

  const activePillar = SUBTAB_TO_PILLAR[topicSubtab];
  const childTabs = PILLAR_CHILD_TABS[activePillar];

  const isRiverOpen = topicSubtab === "river";
  const isGraphOpen = topicSubtab === "graph";
  const isMotifsOpen = topicSubtab === "motifs";
  const needsGraph =
    topicSubtab === "bridges" ||
    topicSubtab === "meshalim" ||
    topicSubtab === "lineage" ||
    topicSubtab === "expounders" ||
    topicSubtab === "graph" ||
    topicSubtab === "node";

  const kushyaIndexPath =
    manifest?.entrypoints.kushya_index ?? "data/indexes/kushya_index.json";
  const topologyPath =
    manifest?.entrypoints.graph_topology ?? "data/indexes/graph_topology.json";
  const hasTopologyFile = hasDataModule(topologyPath);

  const { data: topologyDoc } = useQuery({
    ...graphTopologyQueryOptions(topologyPath),
    enabled: isGraphOpen && hasTopologyFile,
  });

  const crossYearPath =
    manifest?.entrypoints.cross_year_matrix ?? "data/indexes/cross_year_matrix.json";
  const hasCrossYearFile = hasDataModule(crossYearPath);
  const { data: crossYearDoc, isLoading: crossYearLoading } = useQuery({
    ...crossYearMatrixQueryOptions(crossYearPath),
    enabled: isRiverOpen && hasCrossYearFile,
  });

  const crossYearGroups = useMemo<readonly CrossYearGroupView[]>(() => {
    if (!isRiverOpen) return [];
    const groups = filterCrossYearMatrixGroups(
      crossYearDoc,
      {},
      Object.values(maamarCache),
    );
    return groups.map((g) => mapCrossYearGroupToView(g, tocById));
  }, [crossYearDoc, isRiverOpen, maamarCache, tocById]);

  const exactFocusedGroupId = useMemo<string | null>(() => {
    const trimmed = deferredQuery.trim();
    if (trimmed === "") return null;
    const hit = crossYearGroups.find(
      (g) => g.groupId.toLowerCase() === trimmed.toLowerCase(),
    );
    if (hit !== undefined) return hit.groupId;
    return /^cy-[a-z0-9_-]+$/i.test(trimmed) ? trimmed : null;
  }, [crossYearGroups, deferredQuery]);

  const focusedCrossYearGroup = useMemo(
    () =>
      exactFocusedGroupId !== null
        ? crossYearGroups.find(
            (g) => g.groupId.toLowerCase() === exactFocusedGroupId.toLowerCase(),
          ) ?? null
        : null,
    [crossYearGroups, exactFocusedGroupId],
  );

  const isKushyaOpenForFallback =
    topicSubtab === "questions" && !hasDataModule(kushyaIndexPath);

  useEffect(() => {
    if (needsGraph || isKushyaOpenForFallback) {
      void actions.ensureGraphForTopics?.();
    }
    if (isMotifsOpen) {
      void actions.ensureCollectiveMotifsForTopics?.();
    }
  }, [actions, isKushyaOpenForFallback, isMotifsOpen, needsGraph]);

  // Lightweight cross-tab search hint counts over already-loaded indexes (zero extra fetches)
  const crossTabHints = useMemo(() => {
    if (q === "") return [];
    const hints: { readonly subtab: TopicSubtab; readonly label: string; readonly count: number }[] = [];
    if (topicSubtab !== "concepts" && topics !== null) {
      const cnt = topics.topics.filter((t) =>
        matchesQuery([t.term_he, t.glossary_definition_he], q, { domain: "topic" }),
      ).length;
      if (cnt > 0) hints.push({ subtab: "concepts", label: dict.subtabConcepts, count: cnt });
    }
    if (topicSubtab !== "motifs" && collectiveMotifs !== null) {
      const cnt = collectiveMotifs.motifs.filter((m) =>
        matchesQuery([m.title_he, m.base_locus_he ?? ""], q, { domain: "topic" }),
      ).length;
      if (cnt > 0) hints.push({ subtab: "motifs", label: dict.subtabMotifs, count: cnt });
    }
    if (topicSubtab !== "bridges" && graph !== null) {
      const cnt = (graph.halacha_bridge_graph ?? []).filter((b) =>
        matchesQuery([b.halacha_display_he ?? "", b.halacha_work_he ?? ""], q, { domain: "topic" }),
      ).length;
      if (cnt > 0) hints.push({ subtab: "bridges", label: dict.pillarBridges, count: cnt });
    }
    if (topicSubtab !== "meshalim" && graph !== null) {
      const cnt = (graph.mashal_index ?? []).filter((m) =>
        matchesQuery([m.title_he, ...(m.keywords_he ?? [])], q, { domain: "topic" }),
      ).length;
      if (cnt > 0) hints.push({ subtab: "meshalim", label: dict.subtabMeshalim, count: cnt });
    }
    return hints;
  }, [collectiveMotifs, dict, graph, q, topicSubtab, topics]);

  const hasGraphExpoundersPillar = hasDataModule(GRAPH_PILLAR_PATHS.expounders);
  const { data: graphExplorerExpounders } = useQuery({
    ...graphPillarQueryOptions("expounders"),
    enabled:
      isGraphOpen &&
      graph?.citation_expounder_graph === undefined &&
      hasGraphExpoundersPillar,
  });
  const graphWithExpounders = useMemo(() => {
    if (graph === null) return graphExplorerExpounders ?? null;
    if (
      graph.citation_expounder_graph !== undefined ||
      graphExplorerExpounders?.citation_expounder_graph === undefined
    ) {
      return graph;
    }
    return {
      ...graph,
      citation_expounder_graph: graphExplorerExpounders.citation_expounder_graph,
    };
  }, [graph, graphExplorerExpounders]);

  const sciteItems = useMemo(
    () => (isGraphOpen ? buildSciteExplorerItems(graphWithExpounders, q) : []),
    [graphWithExpounders, isGraphOpen, q],
  );
  const genealogyRoots = useMemo(
    () => (isGraphOpen ? buildGenealogyRoots(graphWithExpounders, q) : []),
    [graphWithExpounders, isGraphOpen, q],
  );
  const computeShortestBridges = useCallback(
    (fromMid: string, toMid: string) =>
      findShortestBridges(fromMid, toMid, graphWithExpounders, tocById, topologyDoc),
    [graphWithExpounders, tocById, topologyDoc],
  );

  const subtabs: readonly {
    readonly pillar: TopicPillarId;
    readonly id: TopicSubtab;
    readonly label: string;
  }[] = [
    { pillar: "concepts", id: "concepts", label: dict.pillarConcepts },
    { pillar: "questions", id: "questions", label: dict.pillarQuestions },
    { pillar: "bridges", id: "bridges", label: dict.pillarBridges },
    { pillar: "lineage", id: "lineage", label: dict.pillarLineage },
    { pillar: "explore", id: "river", label: dict.pillarExplore },
  ];

  if (topicSubtab === "node") {
    return (
      <GraphNodeView
        nodeId={topicNodeId ?? ""}
        fromMaamarId={topicNodeFromMaamarId}
      />
    );
  }

  let bodyNode: ReactNode;
  if (topicSubtab === "concepts") {
    bodyNode = (
      <TopicsConceptsTab
        topics={topics}
        tocById={tocById}
        uiLang={uiLang}
        q={q}
        actions={actions}
      />
    );
  } else if (topicSubtab === "primers") {
    bodyNode = <BiureiMusagimSection searchQuery={q} />;
  } else if (topicSubtab === "questions") {
    bodyNode = (
      <TopicsQuestionsTab
        graph={graph}
        kushyaIndexPath={kushyaIndexPath}
        tocById={tocById}
        uiLang={uiLang}
        q={q}
        actions={actions}
      />
    );
  } else if (topicSubtab === "motifs") {
    bodyNode = (
      <TopicsMotifsTab
        collectiveMotifs={collectiveMotifs}
        tocById={tocById}
        uiLang={uiLang}
        q={q}
        actions={actions}
      />
    );
  } else if (
    topicSubtab === "bridges" ||
    topicSubtab === "meshalim" ||
    topicSubtab === "lineage" ||
    topicSubtab === "expounders"
  ) {
    bodyNode = (
      <TopicsGraphSubtab
        topicSubtab={topicSubtab}
        graph={graph}
        tocById={tocById}
        uiLang={uiLang}
        q={q}
        actions={actions}
      />
    );
  } else if (topicSubtab === "dynasty") {
    bodyNode = <DynasticLineageMap searchQuery={q} />;
  } else if (topicSubtab === "river") {
    bodyNode = (
      <CrossYearMatrixView
        uiLang={uiLang}
        groups={crossYearGroups}
        tocById={tocById}
        isLoading={hasCrossYearFile && crossYearLoading}
        initialGroupId={exactFocusedGroupId}
        q={exactFocusedGroupId !== null ? "" : q}
      />
    );
  } else {
    bodyNode = (
      <GraphExplorerPanel
        uiLang={uiLang}
        flatTocList={flatTocList}
        tocById={tocById}
        sciteItems={sciteItems}
        genealogyRoots={genealogyRoots}
        computeShortestBridges={computeShortestBridges}
      />
    );
  }

  return (
    <>
      <header className="index-hero" dir={dir}>
        <h2 dir={dir}>{dict.topicsHeroTitle}</h2>
        <p dir={dir}>{dict.topicsHeroSub}</p>
        <nav className="index-subtabs" aria-label={dict.topicsPillarsNavAria} dir={dir}>
          {subtabs.map((tab) => {
            const active = activePillar === tab.pillar;
            return (
              <a
                key={tab.pillar}
                className={`subtab-btn${active ? " active" : ""}`}
                data-subtab={tab.id}
                data-pillar={tab.pillar}
                href={actions.buildTopicsUrl?.(tab.id, effectiveSearchInput) ?? `/topics/${tab.id}`}
                aria-current={active ? "page" : undefined}
                dir={dir}
              >
                {tab.label}
              </a>
            );
          })}
        </nav>
        {childTabs.length > 1 && (
          <nav
            className="topics-child-tabs"
            aria-label={dict.topicsChildTabsNavAria}
            dir={dir}
          >
            {childTabs.map((child) => {
              const active = topicSubtab === child.id;
              return (
                <a
                  key={child.id}
                  className={`topics-child-tab${active ? " active" : ""}`}
                  data-child-subtab={child.id}
                  href={actions.buildTopicsUrl?.(child.id, effectiveSearchInput) ?? `/topics/${child.id}`}
                  aria-current={active ? "page" : undefined}
                  dir={dir}
                >
                  {child.getLabel(dict)}
                </a>
              );
            })}
          </nav>
        )}
        <div className="topics-search-toolbar" dir={dir}>
          <input
            type="search"
            id="topic-search"
            className="wide-search"
            placeholder={dict.topicSearchPlaceholder}
            dir={dir}
            value={effectiveSearchInput}
            onChange={(e) => actions.setTopicQuery?.(e.target.value, false)}
            onBlur={(e) => actions.setTopicQuery?.(e.target.value, true)}
          />
        </div>
        {isRiverOpen && exactFocusedGroupId !== null && (
          <div
            className="topics-cross-tab-hints"
            dir={dir}
            data-focused-cross-year-banner={exactFocusedGroupId}
          >
            <span>
              {uiLang === "en" ? "Focused cross-year cycle:" : "קבוצה בין-שנתית ממוקדת:"}{" "}
              <strong dir="rtl">{focusedCrossYearGroup?.titleHe ?? exactFocusedGroupId}</strong>
            </span>
            <button
              type="button"
              className="subtle-btn"
              data-clear-focused-cross-year="1"
              onClick={() => {
                actions.setTopicQuery?.("", true);
              }}
            >
              {uiLang === "en" ? "Show all cycles" : "הצג את כל הקבוצות"}
            </button>
          </div>
        )}
        {crossTabHints.length > 0 && (
          <div className="topics-cross-tab-hints" dir={dir} data-topics-crosstab-hints="1">
            <span>{dict.topicsCrossTabMatchesLead}</span>
            {crossTabHints.map((h) => (
              <a
                key={h.subtab}
                className="occ-chip filter-chip-btn"
                href={actions.buildTopicsUrl?.(h.subtab, topicQuery) ?? `/topics/${h.subtab}`}
                dir={dir}
              >
                {h.label} ({String(h.count)})
              </a>
            ))}
          </div>
        )}
      </header>
      <div id="topics-content" className="index-results-area">
        {bodyNode}
      </div>
    </>
  );
});
