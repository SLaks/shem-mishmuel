import { useQuery } from "@tanstack/react-query";
import { memo, useMemo, useState, type ReactNode } from "react";
import { biureiMusagimQueryOptions, hasDataModule } from "../../data/queries.ts";
import {
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import {
  MUSAG_DOMAIN_META,
  filterMusagim,
  type BiurMusagEntry,
  type BiureiMusagimDocument,
  type MusagDomain,
} from "../../lib/biureiMusagim.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { intToGematria } from "../../utils/format.ts";
import {
  handleMaamarChipClick,
  handleSourceChipClick,
} from "../common/chipPopupHandlers.ts";
import {
  CHRONOLOGY_TIER_ORDER,
  PRIMER_DIFFICULTY_ORDER,
  classifyPrimerFrequencyBucket,
  formatSourceTierLabel,
  shouldHideSingleMatchedHeader,
  sortItemsByMode,
  useCollapsibleCategories,
  type GroupByOption,
} from "./topicsGroupingHelpers.ts";
import {
  CollapsibleTopicSection,
  TopicsCategoryFilterBar,
  type CategoryFilterOption,
} from "./topicsSectionPrimitives.tsx";
import { useTopicsViewParams, type TopicsSortMode } from "./topicsUrlState.ts";

const DOMAIN_ORDER: readonly MusagDomain[] = [
  "kabbalah",
  "chassidus",
  "avodah",
  "machshavah",
  "lomdus",
];

const PRIMER_GROUP_IDS: readonly string[] = ["domain", "difficulty", "frequency", "root_era"];
const FREQ_ORDER: readonly string[] = ["high", "medium", "low"];

function primerRootTier(m: BiurMusagEntry): number {
  let minTier = 7;
  for (const rs of m.root_sources) {
    if (rs.chronology_tier < minTier) minTier = rs.chronology_tier;
  }
  return minTier;
}

export interface BiureiMusagimSectionProps {
  readonly searchQuery: string;
}

export const BiureiMusagimSection = memo(function BiureiMusagimSection({
  searchQuery,
}: BiureiMusagimSectionProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const tocById = useAppSelector((s) => s.tocById);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";

  const params = useTopicsViewParams("domain", PRIMER_GROUP_IDS);
  const [expandedId, setExpandedId] = useState<string>("");

  const path = manifest?.entrypoints.biurei_musagim ?? "data/indexes/biurei_musagim.json";
  const hasFile = hasDataModule(path);

  const { data: doc } = useQuery({
    ...biureiMusagimQueryOptions<BiureiMusagimDocument>(path),
    enabled: hasFile,
  });

  const searchFiltered = useMemo(
    () => filterMusagim(doc, searchQuery, "all"),
    [doc, searchQuery],
  );

  const groupKeyFor = useMemo<(m: BiurMusagEntry) => string>(() => {
    if (params.groupBy === "difficulty") {
      return (m) => m.difficulty ?? "intermediate";
    }
    if (params.groupBy === "frequency") {
      return (m) => classifyPrimerFrequencyBucket(m.corpus_count);
    }
    if (params.groupBy === "root_era") {
      return (m) => String(primerRootTier(m));
    }
    return (m) => m.domain;
  }, [params.groupBy]);

  const groupLabelFor = useMemo<(gid: string) => string>(() => {
    if (params.groupBy === "difficulty") {
      return (gid) => dict.primerDifficultyLabels[gid] ?? gid;
    }
    if (params.groupBy === "frequency") {
      return (gid) => dict.topicsPrimerFreqLabels[gid] ?? gid;
    }
    if (params.groupBy === "root_era") {
      return (gid) => formatSourceTierLabel(Number(gid) as 1 | 2 | 3 | 4 | 5 | 6 | 7, uiLang);
    }
    return (gid) => {
      const meta = MUSAG_DOMAIN_META[gid as MusagDomain];
      return isEn ? meta.labelEn : meta.labelHe;
    };
  }, [dict.primerDifficultyLabels, dict.topicsPrimerFreqLabels, isEn, params.groupBy, uiLang]);

  const groupOrder = useMemo<readonly string[]>(() => {
    if (params.groupBy === "difficulty") return PRIMER_DIFFICULTY_ORDER;
    if (params.groupBy === "frequency") return FREQ_ORDER;
    if (params.groupBy === "root_era") return CHRONOLOGY_TIER_ORDER.map(String);
    return DOMAIN_ORDER;
  }, [params.groupBy]);

  const filterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const m of searchFiltered) {
      const k = groupKeyFor(m);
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
    const map = new Map<string, BiurMusagEntry[]>();
    for (const m of searchFiltered) {
      const k = groupKeyFor(m);
      if (params.activeCat !== null && k !== params.activeCat) continue;
      const list = map.get(k) ?? [];
      list.push(m);
      map.set(k, list);
    }
    return groupOrder
      .map((gid) => ({
        id: gid,
        label: groupLabelFor(gid),
        items: sortItemsByMode(map.get(gid) ?? [], params.sortBy, {
          getCount: (m) => m.corpus_count,
          getLabel: (m) => (isEn ? m.translit_en : m.term_he),
        }),
      }))
      .filter((g) => g.items.length > 0);
  }, [groupKeyFor, groupLabelFor, groupOrder, isEn, params.activeCat, params.sortBy, searchFiltered]);

  const sectionIds = useMemo(
    () => grouped.map((g) => `primer-${params.groupBy}-${g.id}`),
    [grouped, params.groupBy],
  );
  const collapseState = useCollapsibleCategories(sectionIds, `primers-${params.groupBy}`);

  const groupOptions = useMemo<readonly GroupByOption[]>(
    () => [
      { id: "domain", label: dict.topicsGroupLabels["domain"] ?? "Domain" },
      { id: "difficulty", label: dict.topicsGroupLabels["difficulty"] ?? "Depth" },
      { id: "frequency", label: dict.topicsGroupLabels["frequency"] ?? "Frequency" },
      { id: "root_era", label: dict.topicsGroupLabels["root_era"] ?? "Root Era" },
    ],
    [dict.topicsGroupLabels],
  );

  const sortOptions = useMemo<readonly { readonly id: TopicsSortMode; readonly label: string }[]>(
    () => [
      { id: "default", label: dict.topicsSortDefault },
      { id: "count", label: dict.topicsSortCount },
      { id: "alpha", label: dict.topicsSortAlpha },
    ],
    [dict.topicsSortAlpha, dict.topicsSortCount, dict.topicsSortDefault],
  );

  const activeFilterLabel =
    params.activeCat !== null
      ? filterOptions.find((o) => o.id === params.activeCat)?.label ?? null
      : null;

  if (doc === undefined || doc.musagim.length === 0) return null;

  const isCompact = params.density === "compact";

  return (
    <section
      className="musagim-browser-section"
      aria-label={isEn ? "Biurei Musagim — Concept Primers" : "ביאורי מושגים בקבלה, חסידות ולמדנות"}
      dir={dir}
    >
      <p className="dynasty-sub" style={{ marginBottom: "0.75rem" }}>
        {isEn
          ? "Two-level primers: Plain Intuition & Sochatchov angle paired with classical root sources."
          : "ביאור דו-שכבתי: הבנה פשוטה וזווית סוכטשוב לצד מקורות השורש הקלאסיים ומראי מקום בקורפוס."}
      </p>

      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={isEn ? "Filter primers by category" : "סנן מושגים לפי קטגוריה"}
        totalCount={searchFiltered.length}
        options={filterOptions}
        activeId={params.activeCat}
        onSelect={(id) => {
          params.setActiveCat(id);
          if (id !== null) collapseState.expandSection(`primer-${params.groupBy}-${id}`);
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
          id: `primer-${params.groupBy}-${g.id}`,
          label: g.label,
          count: g.items.length,
        }))}
        dataTestId="primers"
      />

      {grouped.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noTopicsFound}
        </p>
      ) : (
        grouped.map((group, gIdx) => {
          const secId = `primer-${params.groupBy}-${group.id}`;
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
              <div className={`musagim-cards-grid${isCompact ? " is-compact" : ""}`}>
                {group.items.map((m) => {
                  const isOpen = expandedId === m.musag_id;
                  const domMeta = MUSAG_DOMAIN_META[m.domain];
                  const diffKey = m.difficulty ?? "intermediate";
                  const diffLabel = dict.primerDifficultyLabels[diffKey] ?? diffKey;
                  // Orthogonal tag rule: never repeat the enclosing section header on every card
                  const chipLabel =
                    params.groupBy === "domain"
                      ? diffLabel
                      : params.groupBy === "difficulty"
                        ? isEn
                          ? domMeta.labelEn
                          : domMeta.labelHe
                        : isEn
                          ? domMeta.labelEn
                          : domMeta.labelHe;

                  return (
                    <article key={m.musag_id} className={`musag-card${isCompact ? " is-compact" : ""}`} dir={dir}>
                      <button
                        type="button"
                        className="musag-card-toggle"
                        aria-expanded={isOpen}
                        onClick={() => {
                          setExpandedId(isOpen ? "" : m.musag_id);
                        }}
                      >
                        <span className="musag-card-title-row">
                          <strong className="musag-card-term" dir="rtl">
                            {m.term_pointed_he}
                          </strong>
                          {isEn && <span className="musag-card-translit">{m.translit_en}</span>}
                          <span className="occ-chip">{chipLabel}</span>
                          {m.corpus_count > 0 && params.groupBy !== "frequency" && (
                            <span className="toc-meta-mini">
                              {isEn
                                ? `${String(m.corpus_count)} in corpus`
                                : `${String(m.corpus_count)} מופעים`}
                            </span>
                          )}
                        </span>
                        {(!isCompact || isOpen) && (
                          <span className="musag-card-summary" style={{ display: "block" }}>
                            {isEn ? m.plain_intuition_en : m.plain_intuition_he}
                          </span>
                        )}
                      </button>

                      {isOpen && (
                        <div className="musag-card-details" dir={dir}>
                          {(isEn ? m.analogy_en : m.analogy_he) && (
                            <div className="musag-detail-block">
                              <div className="era-block-label">
                                {isEn ? "Everyday Analogy" : "משל להבנה"}
                              </div>
                              <p>{isEn ? m.analogy_en : m.analogy_he}</p>
                            </div>
                          )}
                          <div className="musag-detail-block">
                            <div className="era-block-label">
                              {isEn ? "Sochatchov / Shem MiShmuel Angle" : "זווית השם משמואל"}
                            </div>
                            <p>{isEn ? m.sochatchov_angle_en : m.sochatchov_angle_he}</p>
                          </div>
                          <div className="musag-detail-block">
                            <div className="era-block-label">
                              {isEn ? "Root Sources" : "מקורות השורש"}
                            </div>
                            <ul className="musag-roots-list">
                              {m.root_sources.map((rs) => (
                                <li key={rs.sefaria_ref}>
                                  <button
                                    type="button"
                                    className="inline-source-chip-btn"
                                    aria-haspopup="dialog"
                                    dir="rtl"
                                    onClick={(e) => {
                                      handleSourceChipClick(e, {
                                        id: `musag-root:${rs.sefaria_ref}`,
                                        labelHe: rs.display_ref_he,
                                        subLabelHe: isEn ? rs.work_en : rs.work_he,
                                        authorNameHe: rs.work_he,
                                        sefariaRef: rs.sefaria_ref,
                                        biurNoteHe: isEn ? rs.note_en : rs.note_he,
                                      });
                                    }}
                                  >
                                    {rs.display_ref_he}
                                  </button>{" "}
                                  <span className="toc-meta-mini">
                                    ({isEn ? rs.work_en : rs.work_he})
                                  </span>
                                  {" — "}
                                  <span>{isEn ? rs.note_en : rs.note_he}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                          {m.corpus_occurrences.length > 0 && (
                            <div className="musag-detail-block">
                              <div className="era-block-label">
                                {isEn ? "Sample Discourses" : "מאמרים לדוגמה"}
                              </div>
                              <div className="dynasty-sample-links">
                                {m.corpus_occurrences.slice(0, 4).map((occ) => {
                                  const te = tocById[occ.maamar_id];
                                  const secLbl = sectionTitleUi(
                                    uiLang,
                                    te?.section_id ?? occ.section_id,
                                    te?.section_title_he ?? "",
                                  );
                                  const yrLbl = yearDisplayUi(
                                    uiLang,
                                    te?.year_he ?? occ.year_he,
                                    te?.year_numeric,
                                  );
                                  const segLbl = isEn
                                    ? `Seg. ${String(occ.seg_index)}`
                                    : `אות ${intToGematria(occ.seg_index)}`;
                                  const href =
                                    actions.buildMaamarUrl?.(occ.maamar_id, { seg: occ.seg_index }) ??
                                    `/maamar/${encodeURIComponent(occ.maamar_id)}/${String(occ.seg_index)}`;
                                  const parts = [secLbl, yrLbl, segLbl].filter((p) => p !== "");
                                  return (
                                    <a
                                      key={`${occ.maamar_id}:${String(occ.seg_index)}`}
                                      className="subtle-btn"
                                      href={href}
                                      aria-haspopup="dialog"
                                      onClick={(e) => {
                                        handleMaamarChipClick(e, {
                                          id: `musag-occ:${occ.maamar_id}:${String(occ.seg_index)}`,
                                          maamarId: occ.maamar_id,
                                          labelHe: te?.header_he ?? parts.join(" · "),
                                          subLabelHe: parts.join(" · "),
                                          segIndex: occ.seg_index,
                                          href,
                                        });
                                      }}
                                    >
                                      {parts.join(" · ")}
                                    </a>
                                  );
                                })}
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            </CollapsibleTopicSection>
          );
        })
      )}
    </section>
  );
});
