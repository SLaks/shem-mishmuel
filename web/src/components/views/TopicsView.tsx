import { useQuery } from "@tanstack/react-query";
import {
  memo,
  useCallback,
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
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

interface ProgressiveBatchProps<T> {
  readonly items: readonly T[];
  readonly uiLang: UiLang;
  readonly renderItem: (item: T) => ReactNode;
}

function ProgressiveBatchList<T>({
  items,
  uiLang,
  renderItem,
}: ProgressiveBatchProps<T>): ReactNode {
  const [visibleCount, setVisibleCount] = useState(80);
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const hasMore = visibleCount < items.length;
  const dir = getUiDir(uiLang);

  useEffect(() => {
    if (!hasMore || typeof IntersectionObserver !== "function") return;
    const el = sentinelRef.current;
    if (el === null) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisibleCount((prev) => Math.min(items.length, prev + 100));
        }
      },
      { rootMargin: "800px" },
    );
    obs.observe(el);
    return () => {
      obs.disconnect();
    };
  }, [hasMore, items.length]);

  const visibleItems = items.slice(0, visibleCount);

  return (
    <>
      {visibleItems.map(renderItem)}
      {hasMore && (
        <div
          ref={sentinelRef}
          dir={dir}
          style={{ textAlign: "center", padding: "0.75rem 0" }}
        >
          <button
            type="button"
            className="subtle-btn"
            onClick={() => {
              setVisibleCount((prev) => Math.min(items.length, prev + 100));
            }}
          >
            {uiLang === "en"
              ? `Show more (${String(items.length - visibleCount)} remaining)`
              : `הצג עוד (${String(items.length - visibleCount)} נוספים)`}
          </button>
        </div>
      )}
    </>
  );
}

interface SingleQuestionItem {
  readonly key: string;
  readonly badgeLabel: string;
  readonly chipText: string;
  readonly headerHe: string;
  readonly questionHe: string;
  readonly href: string;
}

type TopicPillarId = "concepts" | "questions" | "bridges" | "lineage" | "explore";

const SUBTAB_TO_PILLAR: Readonly<Record<TopicSubtab, TopicPillarId>> = {
  concepts: "concepts",
  meshalim: "concepts",
  questions: "questions",
  motifs: "questions",
  bridges: "bridges",
  lineage: "lineage",
  expounders: "lineage",
  river: "explore",
  graph: "explore",
};

const PILLAR_SECTION_IDS: Readonly<Record<TopicPillarId, readonly string[]>> = {
  concepts: ["biurei-musagim", "concepts", "meshalim"],
  questions: ["kushya-matrix", "kushya-single", "motifs"],
  bridges: ["halacha-bridges", "rare-pairs"],
  lineage: ["dynasty-map", "lineage", "expounders"],
  explore: ["river", "graph-explorer"],
};

function defaultCollapsedForSubtab(subtab: TopicSubtab): ReadonlySet<string> {
  switch (subtab) {
    case "concepts":
      return new Set(["meshalim"]);
    case "meshalim":
      return new Set(["biurei-musagim", "concepts"]);
    case "questions":
      return new Set(["motifs"]);
    case "motifs":
      return new Set(["kushya-matrix", "kushya-single"]);
    case "bridges":
      return new Set();
    case "lineage":
      return new Set(["expounders"]);
    case "expounders":
      return new Set(["dynasty-map", "lineage"]);
    case "river":
      return new Set(["graph-explorer"]);
    case "graph":
      return new Set(["river"]);
  }
}

function TopicSectionChevron({ collapsed }: { readonly collapsed: boolean }): ReactNode {
  return (
    <svg
      className={`topics-section-chevron${collapsed ? " is-collapsed" : ""}`}
      width="14"
      height="14"
      viewBox="0 0 16 16"
      aria-hidden="true"
    >
      <path
        d="M4 6l4 4 4-4"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

interface CollapsibleTopicSectionProps {
  readonly id: string;
  readonly heading: string;
  readonly dir: "ltr" | "rtl";
  readonly collapsed: boolean;
  readonly onToggle: (id: string) => void;
  readonly marginTop?: string | undefined;
  readonly children: ReactNode;
}

function CollapsibleTopicSection({
  id,
  heading,
  dir,
  collapsed,
  onToggle,
  marginTop,
  children,
}: CollapsibleTopicSectionProps): ReactNode {
  return (
    <section
      className={`topics-collapsible-section${collapsed ? " is-collapsed" : ""}`}
      data-topics-section={id}
      style={marginTop !== undefined ? { marginTop } : undefined}
    >
      <h3 className="graph-section-heading topics-section-heading-wrap" dir={dir}>
        <button
          type="button"
          className="topics-section-toggle"
          aria-expanded={!collapsed}
          data-topics-section-toggle={id}
          dir={dir}
          onClick={() => {
            onToggle(id);
          }}
        >
          <TopicSectionChevron collapsed={collapsed} />
          <span>{heading}</span>
        </button>
      </h3>
      <div className="topics-section-body" hidden={collapsed}>
        {collapsed ? null : children}
      </div>
    </section>
  );
}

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

interface SectionCollapseProps {
  readonly collapsedSections: ReadonlySet<string>;
  readonly onToggleSection: (id: string) => void;
}

interface TopicsConceptsTabProps extends SectionCollapseProps {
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
  collapsedSections,
  onToggleSection,
}: TopicsConceptsTabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const [activeFacetId, setActiveFacetId] = useState<string | null>(null);

  const facetsById = useMemo<Readonly<Record<string, TopicFacet>>>(() => {
    const map: Record<string, TopicFacet> = {};
    for (const f of topics?.facets ?? []) map[f.facet_id] = f;
    return map;
  }, [topics]);

  const filtered = useMemo<readonly TopicItem[]>(() => {
    if (topics === null) return [];
    return topics.topics.filter((top) => {
      if (activeFacetId !== null && top.facet_id !== activeFacetId) return false;
      if (q === "") return true;
      return matchesQuery(
        [
          top.term_he,
          ...(top.aliases_he ?? []),
          top.glossary_definition_he,
          FACET_LABELS_EN[top.facet_id] ?? "",
          facetsById[top.facet_id]?.label_he ?? "",
        ],
        q,
        { domain: "topic" },
      );
    });
  }, [activeFacetId, facetsById, topics, q]);

  if (topics === null) {
    return (
      <>
        <CollapsibleTopicSection
          id="biurei-musagim"
          heading={dict.biureiMusagimHeading}
          dir={dir}
          collapsed={collapsedSections.has("biurei-musagim")}
          onToggle={onToggleSection}
        >
          <BiureiMusagimSection searchQuery={q} />
        </CollapsibleTopicSection>
        <CollapsibleTopicSection
          id="concepts"
          heading={dict.conceptsIndexHeading}
          dir={dir}
          collapsed={collapsedSections.has("concepts")}
          onToggle={onToggleSection}
          marginTop="1.4rem"
        >
          <div className="loading-state" dir={dir}>
            {dict.loadingCorpus}
          </div>
        </CollapsibleTopicSection>
      </>
    );
  }

  if (filtered.length === 0) {
    return (
      <>
        <CollapsibleTopicSection
          id="biurei-musagim"
          heading={dict.biureiMusagimHeading}
          dir={dir}
          collapsed={collapsedSections.has("biurei-musagim")}
          onToggle={onToggleSection}
        >
          <BiureiMusagimSection searchQuery={q} />
        </CollapsibleTopicSection>
        <CollapsibleTopicSection
          id="concepts"
          heading={`${dict.conceptsIndexHeading} (0)`}
          dir={dir}
          collapsed={collapsedSections.has("concepts")}
          onToggle={onToggleSection}
          marginTop="1.4rem"
        >
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        </CollapsibleTopicSection>
      </>
    );
  }

  return (
    <>
      <CollapsibleTopicSection
        id="biurei-musagim"
        heading={dict.biureiMusagimHeading}
        dir={dir}
        collapsed={collapsedSections.has("biurei-musagim")}
        onToggle={onToggleSection}
      >
        <BiureiMusagimSection searchQuery={q} />
      </CollapsibleTopicSection>
      <CollapsibleTopicSection
        id="concepts"
        heading={`${dict.conceptsIndexHeading} (${String(filtered.length)})`}
        dir={dir}
        collapsed={collapsedSections.has("concepts")}
        onToggle={onToggleSection}
        marginTop="1.4rem"
      >
      <ProgressiveBatchList
        key={`${q}\0${activeFacetId ?? ""}`}
        items={filtered}
        uiLang={uiLang}
        renderItem={(top) => {
          const facet = facetsById[top.facet_id];
          const facetText =
            uiLang === "en"
              ? FACET_LABELS_EN[top.facet_id] ?? facet?.label_he ?? ""
              : facet?.label_he ?? "";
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
                      setActiveFacetId((prev) => (prev === top.facet_id ? null : top.facet_id));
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
    </>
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

interface TopicsQuestionsTabProps extends SectionCollapseProps {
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
  collapsedSections,
  onToggleSection,
}: TopicsQuestionsTabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const hasKushyaShard = hasDataModule(kushyaIndexPath);
  const [activeAnchorRef, setActiveAnchorRef] = useState<string | null>(null);

  const isKushyaOpen =
    !collapsedSections.has("kushya-matrix") || !collapsedSections.has("kushya-single");
  const { data: kushyaDoc, isLoading: kushyaLoading } = useQuery({
    ...kushyaIndexQueryOptions<KushyaIndexPayload>(kushyaIndexPath),
    enabled: hasKushyaShard && isKushyaOpen,
  });

  const matrixSource = kushyaDoc?.kushya_matrix ?? graph?.kushya_matrix;

  const matrixCards = useMemo(() => {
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
  }, [activeAnchorRef, matrixSource, q]);

  const singleItems = useMemo<readonly SingleQuestionItem[]>(() => {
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

  if (isKushyaOpen && ((hasKushyaShard && kushyaLoading) || (!hasKushyaShard && graph === null))) {
    return (
      <>
        <CollapsibleTopicSection
          id="kushya-matrix"
          heading={dict.kushyaMatrixHeading}
          dir={dir}
          collapsed={collapsedSections.has("kushya-matrix")}
          onToggle={onToggleSection}
        >
          <div className="loading-state" dir={dir}>
            {dict.loadingQuestions}
          </div>
        </CollapsibleTopicSection>
        <CollapsibleTopicSection
          id="kushya-single"
          heading={dict.kushyaSingleHeading}
          dir={dir}
          collapsed={collapsedSections.has("kushya-single")}
          onToggle={onToggleSection}
          marginTop="1.4rem"
        >
          <div className="loading-state" dir={dir}>
            {dict.loadingQuestions}
          </div>
        </CollapsibleTopicSection>
      </>
    );
  }

  if (matrixCards.length === 0 && singleItems.length === 0) {
    return (
      <>
        <CollapsibleTopicSection
          id="kushya-matrix"
          heading={`${dict.kushyaMatrixHeading} (0)`}
          dir={dir}
          collapsed={collapsedSections.has("kushya-matrix")}
          onToggle={onToggleSection}
        >
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        </CollapsibleTopicSection>
        <CollapsibleTopicSection
          id="kushya-single"
          heading={`${dict.kushyaSingleHeading} (0)`}
          dir={dir}
          collapsed={collapsedSections.has("kushya-single")}
          onToggle={onToggleSection}
          marginTop="1.4rem"
        >
          <div />
        </CollapsibleTopicSection>
      </>
    );
  }

  return (
    <>
      <CollapsibleTopicSection
        id="kushya-matrix"
        heading={`${dict.kushyaMatrixHeading} (${String(matrixCards.length)})`}
        dir={dir}
        collapsed={collapsedSections.has("kushya-matrix")}
        onToggle={onToggleSection}
      >
        {matrixCards.map((km) => (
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
        ))}
      </CollapsibleTopicSection>

      <CollapsibleTopicSection
        id="kushya-single"
        heading={`${dict.kushyaSingleHeading} (${String(singleItems.length)})`}
        dir={dir}
        collapsed={collapsedSections.has("kushya-single")}
        onToggle={onToggleSection}
        marginTop="1.4rem"
      >
        <ProgressiveBatchList
          key={q}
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
      </CollapsibleTopicSection>
    </>
  );
});

interface TopicsGraphSubtabProps extends SectionCollapseProps {
  readonly topicSubtab: "bridges" | "meshalim" | "lineage" | "expounders";
  readonly graph: GraphDocument | null;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly q: string;
  readonly actions: Partial<AppBridgeActions>;
  readonly marginTop?: string | undefined;
}

const TopicsGraphSubtab = memo(function TopicsGraphSubtab({
  topicSubtab,
  graph,
  tocById,
  uiLang,
  q,
  actions,
  collapsedSections,
  onToggleSection,
  marginTop,
}: TopicsGraphSubtabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const [activeBridgeStream, setActiveBridgeStream] = useState<string | null>(null);

  const clusters = useMemo(() => {
    if (graph === null || topicSubtab !== "bridges") return [];
    const raw = graph.halacha_bridge_graph ?? [];
    return raw.filter((b) => {
      if (activeBridgeStream !== null && b.halacha_stream !== activeBridgeStream) {
        return false;
      }
      if (q === "") return true;
      return matchesQuery(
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
      );
    });
  }, [activeBridgeStream, graph, topicSubtab, q]);

  const rarePairs = useMemo(() => {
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

  const meshalim = useMemo(() => {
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

  const triads = useMemo(() => {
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

  const expounders = useMemo(() => {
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

  if (graph === null) {
    if (topicSubtab === "bridges") {
      return (
        <>
          <CollapsibleTopicSection
            id="halacha-bridges"
            heading={dict.halachaBridgeGraphHeading}
            dir={dir}
            collapsed={collapsedSections.has("halacha-bridges")}
            onToggle={onToggleSection}
          >
            <div className="loading-state" dir={dir}>
              {dict.loadingBridges}
            </div>
          </CollapsibleTopicSection>
          <CollapsibleTopicSection
            id="rare-pairs"
            heading={dict.rarePairBridgeHeading}
            dir={dir}
            collapsed={collapsedSections.has("rare-pairs")}
            onToggle={onToggleSection}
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
      <CollapsibleTopicSection
        id={sectionId}
        heading={sectionHeading}
        dir={dir}
        collapsed={collapsedSections.has(sectionId)}
        onToggle={onToggleSection}
        marginTop={marginTop}
      >
        <div className="loading-state" dir={dir}>
          {dict.noGraphDataHint}
        </div>
      </CollapsibleTopicSection>
    );
  }

  if (topicSubtab === "expounders") {
    if (expounders.length === 0) {
      return (
        <CollapsibleTopicSection
          id="expounders"
          heading={`${dict.expoundersGraphHeading} (0)`}
          dir={dir}
          collapsed={collapsedSections.has("expounders")}
          onToggle={onToggleSection}
          marginTop={marginTop}
        >
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        </CollapsibleTopicSection>
      );
    }
    return (
      <CollapsibleTopicSection
        id="expounders"
        heading={`${dict.expoundersGraphHeading} (${String(expounders.length)})`}
        dir={dir}
        collapsed={collapsedSections.has("expounders")}
        onToggle={onToggleSection}
        marginTop={marginTop}
      >
        {expounders.map((entry) => (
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
        ))}
      </CollapsibleTopicSection>
    );
  }

  if (topicSubtab === "bridges") {
    if (clusters.length === 0 && rarePairs.length === 0) {
      return (
        <>
          <CollapsibleTopicSection
            id="halacha-bridges"
            heading={`${dict.halachaBridgeGraphHeading} (0)`}
            dir={dir}
            collapsed={collapsedSections.has("halacha-bridges")}
            onToggle={onToggleSection}
          >
            <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
              {dict.noTopicsFound}
            </p>
          </CollapsibleTopicSection>
          <CollapsibleTopicSection
            id="rare-pairs"
            heading={`${dict.rarePairBridgeHeading} (0)`}
            dir={dir}
            collapsed={collapsedSections.has("rare-pairs")}
            onToggle={onToggleSection}
            marginTop="1.4rem"
          >
            <div />
          </CollapsibleTopicSection>
        </>
      );
    }

    return (
      <>
        <CollapsibleTopicSection
          id="halacha-bridges"
          heading={`${dict.halachaBridgeGraphHeading} (${String(clusters.length)})`}
          dir={dir}
          collapsed={collapsedSections.has("halacha-bridges")}
          onToggle={onToggleSection}
        >
          {clusters.map((item) => {
            const streamKey = item.halacha_stream ?? "";
            const isStreamActive = streamKey !== "" && activeBridgeStream === streamKey;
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
                        setActiveBridgeStream((prev) => (prev === streamKey ? null : streamKey));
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
          })}
        </CollapsibleTopicSection>

        <CollapsibleTopicSection
          id="rare-pairs"
          heading={`${dict.rarePairBridgeHeading} (${String(rarePairs.length)})`}
          dir={dir}
          collapsed={collapsedSections.has("rare-pairs")}
          onToggle={onToggleSection}
          marginTop="1.4rem"
        >
          {rarePairs.map((rp) => (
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
          ))}
        </CollapsibleTopicSection>
      </>
    );
  }

  if (topicSubtab === "meshalim") {
    if (meshalim.length === 0) {
      return (
        <CollapsibleTopicSection
          id="meshalim"
          heading={`${dict.mashalIndexHeading} (0)`}
          dir={dir}
          collapsed={collapsedSections.has("meshalim")}
          onToggle={onToggleSection}
          marginTop={marginTop}
        >
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noTopicsFound}
          </p>
        </CollapsibleTopicSection>
      );
    }

    return (
      <CollapsibleTopicSection
        id="meshalim"
        heading={`${dict.mashalIndexHeading} (${String(meshalim.length)})`}
        dir={dir}
        collapsed={collapsedSections.has("meshalim")}
        onToggle={onToggleSection}
        marginTop={marginTop}
      >
        {meshalim.map((item) => (
          <div key={item.mashal_id} className="index-card">
            <h3 dir="rtl">{item.title_he}</h3>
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
  }

  // lineage
  if (triads.length === 0) {
    return (
      <CollapsibleTopicSection
        id="lineage"
        heading={`${dict.lineageTriadHeading} (0)`}
        dir={dir}
        collapsed={collapsedSections.has("lineage")}
        onToggle={onToggleSection}
        marginTop={marginTop}
      >
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noTopicsFound}
        </p>
      </CollapsibleTopicSection>
    );
  }

  return (
    <CollapsibleTopicSection
      id="lineage"
      heading={`${dict.lineageTriadHeading} (${String(triads.length)})`}
      dir={dir}
      collapsed={collapsedSections.has("lineage")}
      onToggle={onToggleSection}
      marginTop={marginTop}
    >
      {triads.map((trd) => {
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
});

interface TopicsMotifsTabProps extends SectionCollapseProps {
  readonly collectiveMotifs: CollectiveMotifsDocument | null;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly q: string;
  readonly actions: Partial<AppBridgeActions>;
  readonly marginTop?: string | undefined;
}

const TopicsMotifsTab = memo(function TopicsMotifsTab({
  collectiveMotifs,
  tocById,
  uiLang,
  q,
  actions,
  collapsedSections,
  onToggleSection,
  marginTop,
}: TopicsMotifsTabProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const filtered = useMemo(() => {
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

  if (collectiveMotifs === null) {
    return (
      <CollapsibleTopicSection
        id="motifs"
        heading={dict.collectiveMotifsHeading}
        dir={dir}
        collapsed={collapsedSections.has("motifs")}
        onToggle={onToggleSection}
        marginTop={marginTop}
      >
        <div className="loading-state" dir={dir}>
          {dict.noGraphDataHint}
        </div>
      </CollapsibleTopicSection>
    );
  }

  if (filtered.length === 0) {
    return (
      <CollapsibleTopicSection
        id="motifs"
        heading={`${dict.collectiveMotifsHeading} (0)`}
        dir={dir}
        collapsed={collapsedSections.has("motifs")}
        onToggle={onToggleSection}
        marginTop={marginTop}
      >
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noMotifsFound}
        </p>
      </CollapsibleTopicSection>
    );
  }

  return (
    <CollapsibleTopicSection
      id="motifs"
      heading={`${dict.collectiveMotifsHeading} (${String(filtered.length)})`}
      dir={dir}
      collapsed={collapsedSections.has("motifs")}
      onToggle={onToggleSection}
      marginTop={marginTop}
    >
      {filtered.map((motif) => (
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
  const [prevSubtab, setPrevSubtab] = useState<TopicSubtab>(topicSubtab);
  const [collapsedSections, setCollapsedSections] = useState<ReadonlySet<string>>(
    () => defaultCollapsedForSubtab(topicSubtab),
  );

  if (prevSubtab !== topicSubtab) {
    setPrevSubtab(topicSubtab);
    setCollapsedSections(defaultCollapsedForSubtab(topicSubtab));
  }

  const toggleSection = useCallback((id: string): void => {
    setCollapsedSections((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const currentTabSectionIds = PILLAR_SECTION_IDS[activePillar];
  const areAllCurrentCollapsed =
    currentTabSectionIds.length > 0 &&
    currentTabSectionIds.every((id) => collapsedSections.has(id));

  const handleToggleCollapseAll = useCallback((): void => {
    setCollapsedSections((prev) => {
      const next = new Set(prev);
      if (areAllCurrentCollapsed) {
        for (const id of currentTabSectionIds) next.delete(id);
      } else {
        for (const id of currentTabSectionIds) next.add(id);
      }
      return next;
    });
  }, [areAllCurrentCollapsed, currentTabSectionIds]);

  const isMeshalimOpen = activePillar === "concepts" && !collapsedSections.has("meshalim");
  const isMotifsOpen = activePillar === "questions" && !collapsedSections.has("motifs");
  const isExpoundersOpen = activePillar === "lineage" && !collapsedSections.has("expounders");
  const isRiverOpen = activePillar === "explore" && !collapsedSections.has("river");
  const isGraphOpen = activePillar === "explore" && !collapsedSections.has("graph-explorer");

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
    activePillar === "questions" &&
    !hasDataModule(kushyaIndexPath) &&
    (!collapsedSections.has("kushya-matrix") || !collapsedSections.has("kushya-single"));

  useEffect(() => {
    if (
      activePillar === "bridges" ||
      activePillar === "lineage" ||
      isMeshalimOpen ||
      isExpoundersOpen ||
      isGraphOpen ||
      isKushyaOpenForFallback
    ) {
      void actions.ensureGraphForTopics?.();
    }
    if (isMotifsOpen) {
      void actions.ensureCollectiveMotifsForTopics?.();
    }
  }, [
    actions,
    activePillar,
    isExpoundersOpen,
    isGraphOpen,
    isKushyaOpenForFallback,
    isMeshalimOpen,
    isMotifsOpen,
  ]);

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
  if (activePillar === "concepts") {
    bodyNode = (
      <>
        <TopicsConceptsTab
          topics={topics}
          tocById={tocById}
          uiLang={uiLang}
          q={q}
          actions={actions}
          collapsedSections={collapsedSections}
          onToggleSection={toggleSection}
        />
        <TopicsGraphSubtab
          topicSubtab="meshalim"
          graph={graph}
          tocById={tocById}
          uiLang={uiLang}
          q={q}
          actions={actions}
          collapsedSections={collapsedSections}
          onToggleSection={toggleSection}
          marginTop="1.4rem"
        />
      </>
    );
  } else if (activePillar === "questions") {
    bodyNode = (
      <>
        <TopicsQuestionsTab
          graph={graph}
          kushyaIndexPath={kushyaIndexPath}
          tocById={tocById}
          uiLang={uiLang}
          q={q}
          actions={actions}
          collapsedSections={collapsedSections}
          onToggleSection={toggleSection}
        />
        <TopicsMotifsTab
          collectiveMotifs={collectiveMotifs}
          tocById={tocById}
          uiLang={uiLang}
          q={q}
          actions={actions}
          collapsedSections={collapsedSections}
          onToggleSection={toggleSection}
          marginTop="1.4rem"
        />
      </>
    );
  } else if (activePillar === "bridges") {
    bodyNode = (
      <TopicsGraphSubtab
        topicSubtab="bridges"
        graph={graph}
        tocById={tocById}
        uiLang={uiLang}
        q={q}
        actions={actions}
        collapsedSections={collapsedSections}
        onToggleSection={toggleSection}
      />
    );
  } else if (activePillar === "lineage") {
    bodyNode = (
      <>
        <CollapsibleTopicSection
          id="dynasty-map"
          heading={dict.dynasticLineageHeading}
          dir={dir}
          collapsed={collapsedSections.has("dynasty-map")}
          onToggle={toggleSection}
        >
          <DynasticLineageMap />
        </CollapsibleTopicSection>
        <TopicsGraphSubtab
          topicSubtab="lineage"
          graph={graph}
          tocById={tocById}
          uiLang={uiLang}
          q={q}
          actions={actions}
          collapsedSections={collapsedSections}
          onToggleSection={toggleSection}
          marginTop="1.4rem"
        />
        <TopicsGraphSubtab
          topicSubtab="expounders"
          graph={graph}
          tocById={tocById}
          uiLang={uiLang}
          q={q}
          actions={actions}
          collapsedSections={collapsedSections}
          onToggleSection={toggleSection}
          marginTop="1.4rem"
        />
      </>
    );
  } else {
    bodyNode = (
      <>
        <CollapsibleTopicSection
          id="river"
          heading={dict.riverHeading}
          dir={dir}
          collapsed={collapsedSections.has("river")}
          onToggle={toggleSection}
        >
          <CrossYearMatrixView
            uiLang={uiLang}
            groups={crossYearGroups}
            tocById={tocById}
            isLoading={hasCrossYearFile && crossYearLoading}
            initialGroupId={exactFocusedGroupId}
            q={exactFocusedGroupId !== null ? "" : q}
          />
        </CollapsibleTopicSection>
        <CollapsibleTopicSection
          id="graph-explorer"
          heading={dict.graphExplorerHeading}
          dir={dir}
          collapsed={collapsedSections.has("graph-explorer")}
          onToggle={toggleSection}
          marginTop="1.4rem"
        >
          <GraphExplorerPanel
            uiLang={uiLang}
            flatTocList={flatTocList}
            tocById={tocById}
            sciteItems={sciteItems}
            genealogyRoots={genealogyRoots}
            computeShortestBridges={computeShortestBridges}
          />
        </CollapsibleTopicSection>
      </>
    );
  }

  return (
    <>
      <header className="index-hero" dir={dir}>
        <h2 dir={dir}>{dict.topicsHeroTitle}</h2>
        <p dir={dir}>{dict.topicsHeroSub}</p>
        <nav className="index-subtabs" dir={dir}>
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
          <button
            type="button"
            className="subtle-btn topics-collapse-all-btn"
            data-topics-collapse-all="1"
            aria-pressed={areAllCurrentCollapsed}
            dir={dir}
            onClick={handleToggleCollapseAll}
          >
            {areAllCurrentCollapsed ? dict.topicsExpandAllBtn : dict.topicsCollapseAllBtn}
          </button>
        </div>
      </header>
      <div id="topics-content" className="index-results-area">
        {bodyNode}
      </div>
    </>
  );
});
