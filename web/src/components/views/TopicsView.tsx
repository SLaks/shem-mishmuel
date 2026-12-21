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
import { matchesQuery } from "../../../search-matcher.js";
import {
  crossYearMatrixQueryOptions,
  graphTopologyQueryOptions,
  hasDataModule,
  kushyaIndexQueryOptions,
} from "../../data/queries.ts";
import {
  buildGenealogyRoots,
  buildSciteExplorerItems,
  filterCrossYearMatrixGroups,
  findShortestBridges,
  type CrossYearGroup,
} from "../../reader/engineAdapters.ts";
import {
  FACET_LABELS_EN,
  REL_LABELS,
  SECTION_LABELS_EN,
  authorNameUi,
  formatRefUi,
  getUiDir,
  getUiStrings,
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
import { ArrowEndIcon } from "../common/Icons.tsx";
import { HighlightedExcerpt } from "../common/HighlightedExcerpt.tsx";
import {
  CrossYearMatrixView,
  type CrossYearGroupView,
} from "./CrossYearMatrixView.tsx";
import { BiureiMusagimSection } from "./BiureiMusagimSection.tsx";
import { DynasticLineageMap } from "./DynasticLineageMap.tsx";
import { GraphExplorerPanel } from "./GraphExplorerPanel.tsx";
import {
  CHRONOLOGY_TIER_ORDER,
  MASHAL_FAMILY_ORDER,
  classifyMashalFamily,
  formatSourceTierLabel,
  resolveSourceTierBucket,
  useCollapsibleCategories,
  type MashalFamilyId,
} from "./topicsGroupingHelpers.ts";
import {
  CollapsibleTopicSection,
  ProgressiveBatchList,
  TopicsCategoryFilterBar,
  type CategoryFilterOption,
} from "./topicsSectionPrimitives.tsx";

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
  readonly badgeLabel: string;
  readonly chipText: string;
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
  const [activeFacetId, setActiveFacetId] = useState<string | null>(null);

  const facetsById = useMemo<Readonly<Record<string, TopicFacet>>>(() => {
    const map: Record<string, TopicFacet> = {};
    for (const f of topics?.facets ?? []) map[f.facet_id] = f;
    return map;
  }, [topics]);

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
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [facetsById, topics, q]);

  const facetLabelFor = useCallback(
    (facetId: string): string => {
      const facet = facetsById[facetId];
      return uiLang === "en"
        ? FACET_LABELS_EN[facetId] ?? facet?.label_he ?? facetId
        : facet?.label_he ?? FACET_LABELS_EN[facetId] ?? facetId;
    },
    [facetsById, uiLang],
  );

  const facetOrder = useMemo<readonly string[]>(() => {
    const order = (topics?.facets ?? []).map((f) => f.facet_id);
    const seen = new Set(order);
    for (const top of searchFiltered) {
      if (!seen.has(top.facet_id)) {
        seen.add(top.facet_id);
        order.push(top.facet_id);
      }
    }
    return order;
  }, [searchFiltered, topics]);

  const filterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const top of searchFiltered) {
      counts.set(top.facet_id, (counts.get(top.facet_id) ?? 0) + 1);
    }
    return facetOrder
      .map((fid) => ({
        id: fid,
        label: facetLabelFor(fid),
        count: counts.get(fid) ?? 0,
      }))
      .filter((opt) => opt.count > 0 || activeFacetId === opt.id);
  }, [activeFacetId, facetLabelFor, facetOrder, searchFiltered]);

  const grouped = useMemo(() => {
    const map = new Map<string, TopicItem[]>();
    for (const top of searchFiltered) {
      if (activeFacetId !== null && top.facet_id !== activeFacetId) continue;
      const list = map.get(top.facet_id) ?? [];
      list.push(top);
      map.set(top.facet_id, list);
    }
    return facetOrder
      .map((fid) => ({
        facetId: fid,
        label: facetLabelFor(fid),
        items: map.get(fid) ?? [],
      }))
      .filter((g) => g.items.length > 0);
  }, [activeFacetId, facetLabelFor, facetOrder, searchFiltered]);

  const sectionIds = useMemo(
    () => grouped.map((g) => `facet-${g.facetId}`),
    [grouped],
  );
  const collapseState = useCollapsibleCategories(sectionIds, "concepts");

  if (topics === null) {
    return (
      <section data-topics-section="concepts">
        <div className="loading-state" dir={dir}>
          {dict.loadingCorpus}
        </div>
      </section>
    );
  }

  return (
    <section data-topics-section="concepts">
      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={dict.topicsFilterByCategoryAria}
        totalCount={searchFiltered.length}
        options={filterOptions}
        activeId={activeFacetId}
        onSelect={(id) => {
          setActiveFacetId(id);
          if (id !== null) collapseState.expandSection(`facet-${id}`);
        }}
        collapseState={collapseState}
        dataTestId="concepts"
      />

      {grouped.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noTopicsFound}
        </p>
      ) : (
        grouped.map((group, gIdx) => {
          const secId = `facet-${group.facetId}`;
          return (
            <CollapsibleTopicSection
              key={secId}
              id={secId}
              heading={group.label}
              count={group.items.length}
              dir={dir}
              collapsed={collapseState.collapsedSections.has(secId)}
              onToggle={collapseState.toggleSection}
              marginTop={gIdx > 0 ? "1.1rem" : undefined}
            >
              <ProgressiveBatchList
                key={`${q}\0${group.facetId}`}
                items={group.items}
                uiLang={uiLang}
                initialCount={40}
                stepCount={80}
                renderItem={(top) => {
                  const facetText = facetLabelFor(top.facet_id);
                  const isFacetActive = activeFacetId === top.facet_id;
                  return (
                    <div key={top.topic_id} className="index-card">
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "0.6rem",
                          flexWrap: "wrap",
                          marginBottom: "0.35rem",
                        }}
                      >
                        <h3 dir="rtl">{top.term_he}</h3>
                        {facetText !== "" && (
                          <button
                            type="button"
                            className={`occ-chip era filter-chip-btn${isFacetActive ? " active" : ""}`}
                            aria-pressed={isFacetActive}
                            data-topic-facet-filter={top.facet_id}
                            dir={dir}
                            onClick={() => {
                              setActiveFacetId((prev) => {
                                const next = prev === top.facet_id ? null : top.facet_id;
                                if (next !== null) collapseState.expandSection(`facet-${next}`);
                                return next;
                              });
                            }}
                          >
                            {facetText}
                          </button>
                        )}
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
                          return (
                            <a
                              key={`${top.topic_id}-${occ.maamar_id}-${String(idx)}`}
                              className="locus-chip"
                              href={href}
                            >
                              <div className="chip-meta-en" dir={dir}>
                                {yrLbl !== "" ? `${secLbl} · ${yrLbl}` : secLbl}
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
  const [activeAnchorRef, setActiveAnchorRef] = useState<string | null>(null);
  const [activeKindFilter, setActiveKindFilter] = useState<string | null>(null);
  const [activeSectionFilter, setActiveSectionFilter] = useState<string | null>(null);

  const showMatrixSection =
    activeKindFilter === null || activeKindFilter === "recurring";
  const showSingleSection =
    activeKindFilter === null ||
    activeKindFilter === "discourse_kushya" ||
    activeKindFilter === "parallel_iyun";
  const visibleQuestionSectionIds = useMemo(() => {
    const ids: string[] = [];
    if (showMatrixSection) ids.push("kushya-matrix");
    if (showSingleSection) ids.push("kushya-single");
    return ids.length > 0 ? ids : QUESTION_SECTION_IDS;
  }, [showMatrixSection, showSingleSection]);
  const collapseState = useCollapsibleCategories(
    visibleQuestionSectionIds,
    "questions",
  );
  const isKushyaOpen =
    !collapseState.collapsedSections.has("kushya-matrix") ||
    !collapseState.collapsedSections.has("kushya-single");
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
        const yrNum = rec.year_numeric ?? rec.year_num ?? entry?.year_numeric;
        const secLbl = sectionTitleUi(uiLang, secId, secTitleHe);
        const yrLbl = yearDisplayUi(uiLang, yrHe, yrNum);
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
          badgeLabel,
          chipText,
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
        const yrLbl = yearDisplayUi(
          uiLang,
          entry?.year_he ?? occ.year_he ?? "",
          entry?.year_numeric ?? occ.year_num,
        );
        fallback.push({
          key: `${km.kushya_id}-${occ.maamar_id}-${String(occ.seg_index)}`,
          kind: "discourse_kushya",
          sectionId: secId,
          badgeLabel: dict.kindDiscourseKushya,
          chipText: `${secLbl} · ${yrLbl}`,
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
    ].filter((opt) => opt.count > 0 || activeKindFilter === opt.id);
  }, [activeKindFilter, baseMatrixCards.length, dict, sectionFilteredSingle]);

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
      activeKindFilter === "discourse_kushya" || activeKindFilter === "parallel_iyun"
        ? []
        : baseMatrixCards,
    [activeKindFilter, baseMatrixCards],
  );

  const singleItems = useMemo(() => {
    if (activeKindFilter === "recurring") return [];
    if (activeKindFilter === "discourse_kushya" || activeKindFilter === "parallel_iyun") {
      return sectionFilteredSingle.filter((i) => i.kind === activeKindFilter);
    }
    return sectionFilteredSingle;
  }, [activeKindFilter, sectionFilteredSingle]);

  const filterBarNode = (
    <TopicsCategoryFilterBar
      uiLang={uiLang}
      ariaLabel={dict.topicsFilterByCategoryAria}
      totalCount={baseMatrixCards.length + sectionFilteredSingle.length}
      options={kindOptions}
      activeId={activeKindFilter}
      onSelect={(id) => {
        setActiveKindFilter(id);
        if (id === "recurring") collapseState.expandSection("kushya-matrix");
        else if (id === "discourse_kushya" || id === "parallel_iyun") {
          collapseState.expandSection("kushya-single");
        }
      }}
      collapseState={collapseState}
      hasExtraActiveFilter={activeAnchorRef !== null || activeSectionFilter !== null}
      onClearAll={() => {
        setActiveAnchorRef(null);
        setActiveSectionFilter(null);
      }}
      dataTestId="questions"
      extraControls={
        availableSections.length > 1 ? (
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

  if (isKushyaOpen && ((hasKushyaShard && kushyaLoading) || (!hasKushyaShard && graph === null))) {
    return (
      <>
        {filterBarNode}
        <CollapsibleTopicSection
          id="kushya-matrix"
          heading={dict.kushyaMatrixHeading}
          dir={dir}
          collapsed={collapseState.collapsedSections.has("kushya-matrix")}
          onToggle={collapseState.toggleSection}
        >
          <div className="loading-state" dir={dir}>
            {dict.loadingQuestions}
          </div>
        </CollapsibleTopicSection>
        <CollapsibleTopicSection
          id="kushya-single"
          heading={dict.kushyaSingleHeading}
          dir={dir}
          collapsed={collapseState.collapsedSections.has("kushya-single")}
          onToggle={collapseState.toggleSection}
          marginTop="1.4rem"
        >
          <div className="loading-state" dir={dir}>
            {dict.loadingQuestions}
          </div>
        </CollapsibleTopicSection>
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
          collapsed={collapseState.collapsedSections.has("kushya-matrix")}
          onToggle={collapseState.toggleSection}
        >
          {matrixCards.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            matrixCards.map((km) => (
              <div key={km.kushya_id} className="index-card">
                <h3 dir="rtl">{km.label_he}</h3>
                {(km.anchor_refs?.length ?? 0) > 0 && (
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
                    return (
                      <a
                        key={`${km.kushya_id}-occ-${occ.maamar_id}-${String(idx)}`}
                        className="locus-chip"
                        href={href}
                      >
                        <div className="chip-meta-en" dir={dir}>
                          {secLbl} · {yrLbl}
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
          collapsed={collapseState.collapsedSections.has("kushya-single")}
          onToggle={collapseState.toggleSection}
          marginTop={showMatrixSection ? "1.4rem" : undefined}
        >
          {singleItems.length === 0 ? (
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          ) : (
            <ProgressiveBatchList
              key={`${q}\0${activeKindFilter ?? ""}\0${activeSectionFilter ?? ""}`}
              items={singleItems}
              uiLang={uiLang}
              renderItem={(item) => (
                <a key={item.key} className="index-card index-card-link" href={item.href}>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.5rem",
                      flexWrap: "wrap",
                      marginBottom: "0.35rem",
                    }}
                  >
                    <span className="kushya-badge" dir={dir}>
                      {item.badgeLabel}
                    </span>
                    <span className="occ-chip" dir={dir}>
                      {item.chipText}
                    </span>
                  </div>
                  <h3 dir="rtl" style={{ fontSize: "1.05rem", marginBottom: "0.35rem" }}>
                    {item.headerHe}
                  </h3>
                  <p className="glossary-def" dir="rtl" style={{ marginBottom: 0 }}>
                    {item.questionHe}
                  </p>
                </a>
              )}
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
  const [activeBridgeFilter, setActiveBridgeFilter] = useState<string | null>(null);
  const [activeMashalFamily, setActiveMashalFamily] = useState<MashalFamilyId | null>(null);
  const [activeLineageStream, setActiveLineageStream] = useState<string | null>(null);
  const [activeExpounderTier, setActiveExpounderTier] = useState<string | null>(null);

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
      .filter((opt) => opt.count > 0 || activeBridgeFilter === opt.id);
    if (searchRarePairs.length > 0 || activeBridgeFilter === "rare_pairs") {
      opts.push({
        id: "rare_pairs",
        label: dict.bridgesFilterRarePairs,
        count: searchRarePairs.length,
      });
    }
    return opts;
  }, [activeBridgeFilter, dict.bridgesFilterRarePairs, searchClusters, searchRarePairs.length, topicSubtab, uiLang]);

  const clusters = useMemo(() => {
    if (activeBridgeFilter === "rare_pairs") return [];
    if (activeBridgeFilter === null) return searchClusters;
    return searchClusters.filter((b) => b.halacha_stream === activeBridgeFilter);
  }, [activeBridgeFilter, searchClusters]);

  const rarePairs = useMemo(() => {
    if (activeBridgeFilter !== null && activeBridgeFilter !== "rare_pairs") return [];
    return searchRarePairs;
  }, [activeBridgeFilter, searchRarePairs]);

  const showHalachaSection = activeBridgeFilter !== "rare_pairs";
  const showRarePairsSection =
    activeBridgeFilter === null || activeBridgeFilter === "rare_pairs";
  const visibleBridgeSectionIds = useMemo(() => {
    const ids: string[] = [];
    if (showHalachaSection) ids.push("halacha-bridges");
    if (showRarePairsSection) ids.push("rare-pairs");
    return ids.length > 0 ? ids : BRIDGE_SECTION_IDS;
  }, [showHalachaSection, showRarePairsSection]);
  const bridgesCollapse = useCollapsibleCategories(
    visibleBridgeSectionIds,
    `graph-subtab-bridges-${topicSubtab}`,
  );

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

  const mashalFilterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (topicSubtab !== "meshalim") return [];
    const counts = new Map<MashalFamilyId, number>();
    for (const item of searchMeshalim) {
      const fam = classifyMashalFamily(item.motif_key);
      counts.set(fam, (counts.get(fam) ?? 0) + 1);
    }
    return MASHAL_FAMILY_ORDER.map((fam) => ({
      id: fam,
      label: dict.mashalFamilyLabels[fam] ?? fam,
      count: counts.get(fam) ?? 0,
    })).filter((opt) => opt.count > 0 || activeMashalFamily === opt.id);
  }, [activeMashalFamily, dict.mashalFamilyLabels, searchMeshalim, topicSubtab]);

  const groupedMeshalim = useMemo(() => {
    if (topicSubtab !== "meshalim") return [];
    const map = new Map<MashalFamilyId, (typeof searchMeshalim)[number][]>();
    for (const item of searchMeshalim) {
      const fam = classifyMashalFamily(item.motif_key);
      if (activeMashalFamily !== null && fam !== activeMashalFamily) continue;
      const list = map.get(fam) ?? [];
      list.push(item);
      map.set(fam, list);
    }
    return MASHAL_FAMILY_ORDER.map((fam) => ({
      family: fam,
      label: dict.mashalFamilyLabels[fam] ?? fam,
      items: map.get(fam) ?? [],
    })).filter((g) => g.items.length > 0);
  }, [activeMashalFamily, dict.mashalFamilyLabels, searchMeshalim, topicSubtab]);

  const meshalimSectionIds = useMemo(
    () => groupedMeshalim.map((g) => `mashal-${g.family}`),
    [groupedMeshalim],
  );
  const meshalimCollapse = useCollapsibleCategories(
    meshalimSectionIds,
    `graph-subtab-meshalim-${topicSubtab}`,
  );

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

  const lineageStreamOrder = useMemo<readonly string[]>(() => {
    const order = [...STREAM_ORDER_LINEAGE];
    const seen = new Set(order);
    for (const trd of searchTriads) {
      const sk = trd.root_nodes?.[0]?.intellectual_stream ?? "other";
      if (!seen.has(sk)) {
        seen.add(sk);
        order.push(sk);
      }
    }
    return order;
  }, [searchTriads]);

  const lineageFilterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (topicSubtab !== "lineage") return [];
    const counts = new Map<string, number>();
    for (const trd of searchTriads) {
      const primary = trd.root_nodes?.[0]?.intellectual_stream ?? "other";
      counts.set(primary, (counts.get(primary) ?? 0) + 1);
    }
    return lineageStreamOrder
      .map((sk) => ({
        id: sk,
        label: streamLabelUi(uiLang, { intellectual_stream: sk }),
        count: counts.get(sk) ?? 0,
      }))
      .filter((opt) => opt.count > 0 || activeLineageStream === opt.id);
  }, [activeLineageStream, lineageStreamOrder, searchTriads, topicSubtab, uiLang]);

  const groupedTriads = useMemo(() => {
    if (topicSubtab !== "lineage") return [];
    const map = new Map<string, (typeof searchTriads)[number][]>();
    for (const trd of searchTriads) {
      const primary = trd.root_nodes?.[0]?.intellectual_stream ?? "other";
      if (activeLineageStream !== null && primary !== activeLineageStream) continue;
      const list = map.get(primary) ?? [];
      list.push(trd);
      map.set(primary, list);
    }
    return lineageStreamOrder
      .map((sk) => ({
        streamKey: sk,
        label: streamLabelUi(uiLang, { intellectual_stream: sk }),
        items: map.get(sk) ?? [],
      }))
      .filter((g) => g.items.length > 0);
  }, [activeLineageStream, lineageStreamOrder, searchTriads, topicSubtab, uiLang]);

  const lineageSectionIds = useMemo(
    () => groupedTriads.map((g) => `lineage-${g.streamKey}`),
    [groupedTriads],
  );
  const lineageCollapse = useCollapsibleCategories(
    lineageSectionIds,
    `graph-subtab-lineage-${topicSubtab}`,
  );

  const searchExpounders = useMemo(() => {
    if (graph === null || topicSubtab !== "expounders") return [];
    const raw = graph.citation_expounder_graph ?? [];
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
  }, [graph, topicSubtab, q]);

  const expounderTierOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    if (topicSubtab !== "expounders") return [];
    const counts = new Map<number, number>();
    for (const entry of searchExpounders) {
      const tier = resolveSourceTierBucket(entry.base_ref, entry.display_he);
      counts.set(tier, (counts.get(tier) ?? 0) + 1);
    }
    return CHRONOLOGY_TIER_ORDER.map((tier) => ({
      id: String(tier),
      label: formatSourceTierLabel(tier, uiLang),
      count: counts.get(tier) ?? 0,
    })).filter((opt) => opt.count > 0 || activeExpounderTier === opt.id);
  }, [activeExpounderTier, searchExpounders, topicSubtab, uiLang]);

  const groupedExpounders = useMemo(() => {
    if (topicSubtab !== "expounders") return [];
    const map = new Map<number, (typeof searchExpounders)[number][]>();
    for (const entry of searchExpounders) {
      const tier = resolveSourceTierBucket(entry.base_ref, entry.display_he);
      if (activeExpounderTier !== null && String(tier) !== activeExpounderTier) continue;
      const list = map.get(tier) ?? [];
      list.push(entry);
      map.set(tier, list);
    }
    return CHRONOLOGY_TIER_ORDER.map((tier) => ({
      tier,
      label: formatSourceTierLabel(tier, uiLang),
      items: map.get(tier) ?? [],
    })).filter((g) => g.items.length > 0);
  }, [activeExpounderTier, searchExpounders, topicSubtab, uiLang]);

  const expounderSectionIds = useMemo(
    () => groupedExpounders.map((g) => `exp-t${String(g.tier)}`),
    [groupedExpounders],
  );
  const expounderCollapse = useCollapsibleCategories(
    expounderSectionIds,
    `graph-subtab-exp-${topicSubtab}`,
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
    return (
      <section data-topics-section="expounders">
        <TopicsCategoryFilterBar
          uiLang={uiLang}
          ariaLabel={dict.sciteFilterByTierAria}
          totalCount={searchExpounders.length}
          options={expounderTierOptions}
          activeId={activeExpounderTier}
          onSelect={(id) => {
            setActiveExpounderTier(id);
            if (id !== null) expounderCollapse.expandSection(`exp-t${id}`);
          }}
          collapseState={expounderCollapse}
          dataTestId="expounders"
        />

        {groupedExpounders.length === 0 ? (
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        ) : (
          groupedExpounders.map((group, gIdx) => {
            const secId = `exp-t${String(group.tier)}`;
            return (
              <CollapsibleTopicSection
                key={secId}
                id={secId}
                heading={group.label}
                count={group.items.length}
                dir={dir}
                collapsed={expounderCollapse.collapsedSections.has(secId)}
                onToggle={expounderCollapse.toggleSection}
                marginTop={gIdx > 0 ? "1.1rem" : undefined}
              >
                <ProgressiveBatchList
                  key={`${q}\0${secId}`}
                  items={group.items}
                  uiLang={uiLang}
                  initialCount={30}
                  stepCount={60}
                  renderItem={(entry) => (
                    <div key={entry.base_ref} className="index-card">
                      <h3 dir="rtl">{entry.display_he}</h3>
                      {entry.angles.map((ang) => (
                        <div
                          key={ang.angle_id}
                          style={{
                            marginTop: "0.65rem",
                            borderTop: "1px solid var(--border-subtle)",
                            paddingTop: "0.5rem",
                          }}
                        >
                          <div dir="rtl" style={{ fontWeight: 700, marginBottom: "0.4rem" }}>
                            {ang.angle_label_he}
                          </div>
                          {ang.external_expounders.length > 0 && (
                            <div className="collective-witness-list" style={{ marginBottom: "0.45rem" }}>
                              {ang.external_expounders.map((ex, i) => (
                                <div key={`${ex.sefaria_ref}-${String(i)}`} className="provider-pill" dir={dir}>
                                  <strong>{ex.display_he}</strong>
                                  <span className="seg-role-tag" style={{ marginInlineStart: "0.35rem" }}>
                                    {ex.relationship_tier === "primary_expounder"
                                      ? dict.expounderPrimaryBadge
                                      : dict.expounderParallelBadge}
                                  </span>
                                  {ex.one_line_note_he ? <span> · {ex.one_line_note_he}</span> : null}
                                </div>
                              ))}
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
                              return (
                                <a
                                  key={`${occ.maamar_id}-${String(occ.seg_index)}-${String(idx)}`}
                                  className="locus-chip"
                                  href={href}
                                >
                                  <div className="chip-meta-en" dir={dir}>
                                    {secLbl} · {yrLbl}
                                  </div>
                                  <div dir="rtl">{occ.title_he}</div>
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
          })
        )}
      </section>
    );
  }

  if (topicSubtab === "bridges") {
    return (
      <>
        <TopicsCategoryFilterBar
          uiLang={uiLang}
          ariaLabel={dict.topicsFilterByCategoryAria}
          allLabel={dict.bridgesFilterAllStreams}
          totalCount={searchClusters.length + searchRarePairs.length}
          options={bridgeFilterOptions}
          activeId={activeBridgeFilter}
          onSelect={(id) => {
            setActiveBridgeFilter(id);
            if (id === "rare_pairs") bridgesCollapse.expandSection("rare-pairs");
            else if (id !== null) bridgesCollapse.expandSection("halacha-bridges");
          }}
          collapseState={bridgesCollapse}
          dataTestId="bridges"
        />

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
              clusters.map((item) => {
                const streamKey = item.halacha_stream ?? "";
                const isStreamActive = streamKey !== "" && activeBridgeFilter === streamKey;
                return (
                  <div key={item.bridge_id} className="index-card">
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "0.6rem",
                        flexWrap: "wrap",
                        marginBottom: "0.35rem",
                      }}
                    >
                      <h3 dir="rtl">
                        {item.halacha_display_he ?? item.halacha_work_he ?? item.halacha_ref ?? ""}
                      </h3>
                      {streamKey !== "" && (
                        <button
                          type="button"
                          className={`occ-chip era filter-chip-btn${isStreamActive ? " active" : ""}`}
                          aria-pressed={isStreamActive}
                          data-bridge-stream-filter={streamKey}
                          dir={dir}
                          onClick={() => {
                            setActiveBridgeFilter((prev) => (prev === streamKey ? null : streamKey));
                          }}
                        >
                          {streamLabelUi(uiLang, { intellectual_stream: streamKey })}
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
                        return (
                          <a
                            key={`${item.bridge_id}-occ-${occ.maamar_id}-${String(idx)}`}
                            className="locus-chip"
                            href={href}
                          >
                            <div className="chip-meta-en" dir={dir}>
                              {secLbl} · {yrLbl}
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
              })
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
              rarePairs.map((rp) => (
                <div key={rp.bridge_id} className="index-card">
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.6rem",
                      flexWrap: "wrap",
                      marginBottom: "0.35rem",
                    }}
                  >
                    <h3 dir="rtl">
                      {rp.display_a_he ?? rp.ref_a ?? ""} ⇄ {rp.display_b_he ?? rp.ref_b ?? ""}
                    </h3>
                    {rp.pair_idf_score !== undefined && (
                      <span className="occ-chip era" dir="ltr">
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
                      return (
                        <a
                          key={`${rp.bridge_id}-occ-${occ.maamar_id}-${String(idx)}`}
                          className="locus-chip"
                          href={href}
                        >
                          <div className="chip-meta-en" dir={dir}>
                            {secLbl} · {yrLbl}
                          </div>
                          <div dir="rtl">{occ.title_he}</div>
                        </a>
                      );
                    })}
                  </div>
                </div>
              ))
            )}
          </CollapsibleTopicSection>
        )}
      </>
    );
  }

  if (topicSubtab === "meshalim") {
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
          activeId={activeMashalFamily}
          onSelect={(id) => {
            const next = id as MashalFamilyId | null;
            setActiveMashalFamily(next);
            if (next !== null) meshalimCollapse.expandSection(`mashal-${next}`);
          }}
          collapseState={meshalimCollapse}
          dataTestId="meshalim"
        />

        {groupedMeshalim.length === 0 ? (
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        ) : (
          groupedMeshalim.map((group, gIdx) => {
            const secId = `mashal-${group.family}`;
            return (
              <CollapsibleTopicSection
                key={secId}
                id={secId}
                heading={group.label}
                count={group.items.length}
                headingTag="h4"
                dir={dir}
                collapsed={meshalimCollapse.collapsedSections.has(secId)}
                onToggle={meshalimCollapse.toggleSection}
                marginTop={gIdx > 0 ? "1.1rem" : undefined}
              >
                {group.items.map((item) => (
                  <div key={item.mashal_id} className="index-card">
                    <h4 dir="rtl">{item.title_he}</h4>
                    {(item.keywords_he?.length ?? 0) > 0 && (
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
                        return (
                          <a
                            key={`${item.mashal_id}-occ-${occ.maamar_id}-${String(idx)}`}
                            className="locus-chip"
                            href={href}
                          >
                            <div className="chip-meta-en" dir={dir}>
                              {secLbl} · {yrLbl}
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
                ))}
              </CollapsibleTopicSection>
            );
          })
        )}
      </section>
    );
  }

  // lineage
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
        activeId={activeLineageStream}
        onSelect={(id) => {
          setActiveLineageStream(id);
          if (id !== null) lineageCollapse.expandSection(`lineage-${id}`);
        }}
        collapseState={lineageCollapse}
        dataTestId="lineage"
      />

      {groupedTriads.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noTopicsFound}
        </p>
      ) : (
        groupedTriads.map((group, gIdx) => {
          const secId = `lineage-${group.streamKey}`;
          return (
            <CollapsibleTopicSection
              key={secId}
              id={secId}
              heading={group.label}
              count={group.items.length}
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
                            {seferTitleUi(rn.target_sefer_he ?? "")}
                          </div>
                          {rn.author_he !== undefined && rn.author_he !== "" && (
                            <div className="text-muted-sm" dir={dir}>
                              {authorNameUi(uiLang, rn.author_he)}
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
                              {dict.triadAvneiNezerLabel}
                            </div>
                            <div dir="rtl" style={{ fontWeight: 700 }}>
                              {seferTitleUi(an.target_sefer_he ?? "")}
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
                            {dict.triadAvneiNezerLabel}
                          </div>
                          <div className="text-muted-sm" dir={dir}>
                            —
                          </div>
                        </div>
                      )}

                      <span className="triad-arrow" aria-hidden="true">
                        <ArrowEndIcon size={16} />
                      </span>

                      <a
                        className="triad-tier-box is-target"
                        href={targetHref}
                        style={{ textDecoration: "none", color: "inherit" }}
                      >
                        <div className="chip-meta-en" dir={dir}>
                          {dict.triadTargetLabel} · {secLbl} · {yrLbl}
                        </div>
                        <div dir="rtl" style={{ fontWeight: 700 }}>
                          {trd.title_he}
                        </div>
                      </a>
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
  const [activeCueFamily, setActiveCueFamily] = useState<string | null>(null);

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

  const cueFamilyOrder = useMemo<readonly string[]>(() => {
    const order = [...MOTIF_CUE_FAMILY_ORDER];
    const seen = new Set(order);
    for (const m of searchFiltered) {
      const cf = m.cue_family ?? "seforim_general";
      if (!seen.has(cf)) {
        seen.add(cf);
        order.push(cf);
      }
    }
    return order;
  }, [searchFiltered]);

  const filterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const m of searchFiltered) {
      const cf = m.cue_family ?? "seforim_general";
      counts.set(cf, (counts.get(cf) ?? 0) + 1);
    }
    return cueFamilyOrder
      .map((cf) => ({
        id: cf,
        label: dict.motifCueFamilyLabels[cf] ?? cf,
        count: counts.get(cf) ?? 0,
      }))
      .filter((opt) => opt.count > 0 || activeCueFamily === opt.id);
  }, [activeCueFamily, cueFamilyOrder, dict.motifCueFamilyLabels, searchFiltered]);

  const grouped = useMemo(() => {
    const map = new Map<string, (typeof searchFiltered)[number][]>();
    for (const m of searchFiltered) {
      const cf = m.cue_family ?? "seforim_general";
      if (activeCueFamily !== null && cf !== activeCueFamily) continue;
      const list = map.get(cf) ?? [];
      list.push(m);
      map.set(cf, list);
    }
    return cueFamilyOrder
      .map((cf) => ({
        cueFamily: cf,
        label: dict.motifCueFamilyLabels[cf] ?? cf,
        items: map.get(cf) ?? [],
      }))
      .filter((g) => g.items.length > 0);
  }, [activeCueFamily, cueFamilyOrder, dict.motifCueFamilyLabels, searchFiltered]);

  const sectionIds = useMemo(
    () => grouped.map((g) => `motif-${g.cueFamily}`),
    [grouped],
  );
  const collapseState = useCollapsibleCategories(sectionIds, "motifs");

  if (collectiveMotifs === null) {
    return (
      <section data-topics-section="motifs">
        <div className="loading-state" dir={dir}>
          {dict.noGraphDataHint}
        </div>
      </section>
    );
  }

  return (
    <section data-topics-section="motifs">
      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={dict.topicsFilterByCategoryAria}
        totalCount={searchFiltered.length}
        options={filterOptions}
        activeId={activeCueFamily}
        onSelect={(id) => {
          setActiveCueFamily(id);
          if (id !== null) collapseState.expandSection(`motif-${id}`);
        }}
        collapseState={collapseState}
        dataTestId="motifs"
      />

      {grouped.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noMotifsFound}
        </p>
      ) : (
        grouped.map((group, gIdx) => {
          const secId = `motif-${group.cueFamily}`;
          return (
            <CollapsibleTopicSection
              key={secId}
              id={secId}
              heading={group.label}
              count={group.items.length}
              dir={dir}
              collapsed={collapseState.collapsedSections.has(secId)}
              onToggle={collapseState.toggleSection}
              marginTop={gIdx > 0 ? "1.1rem" : undefined}
            >
              {group.items.map((motif) => (
                <div key={motif.motif_id} className="index-card">
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.5rem",
                      flexWrap: "wrap",
                      marginBottom: "0.45rem",
                    }}
                  >
                    <h3 dir="rtl">{motif.title_he}</h3>
                    <span className="occ-chip era" dir={dir}>
                      {dict.witnessCountChip(motif.witnesses.length)}
                    </span>
                  </div>

                  {motif.witnesses.length > 0 && (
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
                                {formatRefUi(w.sefaria_ref, w.display_ref_he)}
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
                                    {dict.openInSefaria}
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
                      return (
                        <a
                          key={`${motif.motif_id}-occ-${occ.maamar_id}-${String(idx)}`}
                          className="locus-chip"
                          href={href}
                        >
                          <div className="chip-meta-en" dir={dir}>
                            {yrLbl !== "" ? `${secLbl} · ${yrLbl}` : secLbl}
                          </div>
                          <div dir="rtl">
                            {occ.anchor_exact_he ?? te?.header_he ?? secLbl}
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
  const topicQuery = useAppSelector((s) => s.topicQuery);

  const deferredQuery = useDeferredValue(topicQuery);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const q = deferredQuery.trim().toLowerCase();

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
    topicSubtab === "graph";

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
    return hit?.groupId ?? null;
  }, [crossYearGroups, deferredQuery]);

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

  const sciteItems = useMemo(
    () => (isGraphOpen ? buildSciteExplorerItems(graph, q) : []),
    [graph, isGraphOpen, q],
  );
  const genealogyRoots = useMemo(
    () => (isGraphOpen ? buildGenealogyRoots(graph, q) : []),
    [graph, isGraphOpen, q],
  );
  const computeShortestBridges = useCallback(
    (fromMid: string, toMid: string) =>
      findShortestBridges(fromMid, toMid, graph, tocById, topologyDoc),
    [graph, tocById, topologyDoc],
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
                href={actions.buildTopicsUrl?.(tab.id, topicQuery) ?? `/topics/${tab.id}`}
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
                  href={actions.buildTopicsUrl?.(child.id, topicQuery) ?? `/topics/${child.id}`}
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
            value={topicQuery}
            onChange={(e) => actions.setTopicQuery?.(e.target.value, false)}
            onBlur={(e) => actions.setTopicQuery?.(e.target.value, true)}
          />
        </div>
      </header>
      <div id="topics-content" className="index-results-area">
        {bodyNode}
      </div>
    </>
  );
});
