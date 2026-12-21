import { queryOptions, useQuery } from "@tanstack/react-query";
import { memo, useMemo, useState, type ReactNode } from "react";
import { matchesQuery } from "../../../search-matcher.js";
import { eraAndLineageQueryOptions, hasDataModule } from "../../data/queries.ts";
import {
  courtLabelUi,
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import type { DynastyMasterNode, EraAndLineageDocument } from "../../lib/biureiMusagim.ts";
import { defaultSefariaLookupClient } from "../../lib/sefariaLookup.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { ExternalLinkIcon } from "../common/Icons.tsx";
import {
  CHRONOLOGY_TIER_ORDER,
  formatSourceTierLabel,
  shouldHideSingleMatchedHeader,
  useCollapsibleCategories,
  type GroupByOption,
} from "./topicsGroupingHelpers.ts";
import {
  CollapsibleTopicSection,
  TopicsCategoryFilterBar,
  type CategoryFilterOption,
} from "./topicsSectionPrimitives.tsx";
import { useTopicsViewParams } from "./topicsUrlState.ts";

const COURT_ORDER: readonly string[] = [
  "sochatchov",
  "kotzk",
  "gur",
  "peshischa",
  "izbica",
  "lublin_kozhnitz",
  "besht_maggid",
];

const GENERATION_LABELS: readonly { readonly he: string; readonly en: string }[] = [
  { he: "שורשים (צפת ופראג)", en: "Roots (Safed & Prague)" },
  { he: "ראשית החסידות", en: "Early Chassidus" },
  { he: "לובלין ופשיסחא", en: "Lublin & Peshischa" },
  { he: "פשיסחא וקוצק", en: "Peshischa & Kotzk" },
  { he: "אבני נזר · גור · איזביצה", en: "Avnei Nezer · Ger · Izhbitz" },
  { he: "שם משמואל · שפת אמת", en: "Shem MiShmuel · Sfas Emes" },
];

const DYNASTY_GROUP_IDS: readonly string[] = ["court", "grid", "tier"];

export interface DynasticLineageMapProps {
  readonly searchQuery?: string | undefined;
}

export const DynasticLineageMap = memo(function DynasticLineageMap({
  searchQuery = "",
}: DynasticLineageMapProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const tocById = useAppSelector((s) => s.tocById);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";

  const params = useTopicsViewParams("court", DYNASTY_GROUP_IDS);

  const path = manifest?.entrypoints.era_and_lineage ?? "data/indexes/era_and_lineage.json";
  const hasFile = hasDataModule(path);

  const { data: doc } = useQuery({
    ...eraAndLineageQueryOptions<EraAndLineageDocument>(path),
    enabled: hasFile,
  });

  const [selectedMasterId, setSelectedMasterId] = useState<string>("avnei_nezer");
  const [liveTopicRequestedFor, setLiveTopicRequestedFor] = useState<string>("");

  const q = searchQuery.trim().toLowerCase();

  const searchFilteredMasters = useMemo<readonly DynastyMasterNode[]>(() => {
    const all = doc?.masters ?? [];
    if (q === "") return all;
    return all.filter((m) =>
      matchesQuery(
        [
          m.name_he,
          m.name_en,
          m.title_he,
          m.title_en,
          m.bio_short_he,
          m.bio_short_en,
          courtLabelUi("he", m.court_id),
          courtLabelUi("en", m.court_id),
          ...m.key_works_he,
        ],
        q,
        { domain: "topic" },
      ),
    );
  }, [doc, q]);

  const courtOrder = useMemo<readonly string[]>(() => {
    const seen = new Set<string>(COURT_ORDER);
    const extras: string[] = [];
    for (const m of doc?.masters ?? []) {
      if (!seen.has(m.court_id)) {
        seen.add(m.court_id);
        extras.push(m.court_id);
      }
    }
    return [...COURT_ORDER, ...extras];
  }, [doc]);

  const groupKeyFor = useMemo<(m: DynastyMasterNode) => string>(() => {
    if (params.groupBy === "grid") return (m) => String(Math.max(0, Math.min(5, m.generation_col)));
    if (params.groupBy === "tier") return (m) => String(m.chronology_tier);
    return (m) => m.court_id;
  }, [params.groupBy]);

  const groupLabelFor = useMemo<(gid: string) => string>(() => {
    if (params.groupBy === "grid") {
      return (gid) => {
        const meta = GENERATION_LABELS[Number(gid)];
        return meta !== undefined ? (isEn ? meta.en : meta.he) : gid;
      };
    }
    if (params.groupBy === "tier") {
      return (gid) => formatSourceTierLabel(Number(gid) as 1 | 2 | 3 | 4 | 5 | 6 | 7, uiLang);
    }
    return (gid) => courtLabelUi(uiLang, gid);
  }, [isEn, params.groupBy, uiLang]);

  const groupOrder = useMemo<readonly string[]>(() => {
    if (params.groupBy === "grid") return ["0", "1", "2", "3", "4", "5"];
    if (params.groupBy === "tier") return CHRONOLOGY_TIER_ORDER.map(String);
    return courtOrder;
  }, [courtOrder, params.groupBy]);

  const filterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const m of searchFilteredMasters) {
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
  }, [groupKeyFor, groupLabelFor, groupOrder, params.activeCat, searchFilteredMasters]);

  const groups = useMemo(() => {
    const map = new Map<string, DynastyMasterNode[]>();
    for (const m of searchFilteredMasters) {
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
        masters: (map.get(gid) ?? []).sort((a, b) => a.generation_col - b.generation_col),
      }))
      .filter((g) => g.masters.length > 0);
  }, [groupKeyFor, groupLabelFor, groupOrder, params.activeCat, searchFilteredMasters]);

  const sectionIds = useMemo(
    () => groups.map((g) => `dyn-${params.groupBy}-${g.id}`),
    [groups, params.groupBy],
  );
  const collapseState = useCollapsibleCategories(sectionIds, `dynasty-${params.groupBy}`);

  const visibleMasters = useMemo<readonly DynastyMasterNode[]>(
    () => groups.flatMap((g) => g.masters),
    [groups],
  );

  const selectedMaster = useMemo<DynastyMasterNode | null>(() => {
    const list = visibleMasters.length > 0 ? visibleMasters : doc?.masters ?? [];
    return list.find((m) => m.master_id === selectedMasterId) ?? list[0] ?? null;
  }, [doc, selectedMasterId, visibleMasters]);

  const relatedOral = useMemo(() => {
    if (selectedMaster === null || doc === undefined) return [];
    return doc.oral_traditions.filter((o) => o.master_id === selectedMaster.master_id);
  }, [doc, selectedMaster]);

  const liveSlug = selectedMaster?.sefaria_topic_slug ?? "";
  const shouldFetchLive =
    liveSlug !== "" && liveTopicRequestedFor === selectedMaster?.master_id;

  const { data: liveTopicRes, isLoading: liveTopicLoading } = useQuery({
    ...queryOptions({
      queryKey: ["sefariaTopicBio", liveSlug] as const,
      queryFn: ({ signal }) => defaultSefariaLookupClient.lookupTopic(liveSlug, { signal }),
    }),
    enabled: shouldFetchLive,
  });

  const groupOptions = useMemo<readonly GroupByOption[]>(
    () => [
      { id: "court", label: dict.topicsGroupLabels["court"] ?? "Court" },
      { id: "grid", label: dict.topicsGroupLabels["grid"] ?? "Generation Grid" },
      { id: "tier", label: dict.topicsGroupLabels["tier"] ?? "Tier" },
    ],
    [dict.topicsGroupLabels],
  );

  const activeFilterLabel =
    params.activeCat !== null
      ? filterOptions.find((o) => o.id === params.activeCat)?.label ?? null
      : null;

  if (doc === undefined || doc.masters.length === 0) return null;

  return (
    <section
      className="dynasty-lineage-section"
      aria-label={isEn ? "Who-is-Who Chassidic Dynastic Lineage Map" : "מפת שושלת בית סוכטשוב וקוצק"}
      dir={dir}
    >
      <p className="dynasty-sub" style={{ marginBottom: "0.75rem" }}>
        {isEn
          ? "Select any master to inspect their works, corpus frequency, pre-1932 oral traditions, and live Sefaria Topic bio."
          : "בחרו בכל אדמו״ר או מקור לצפייה בחיבוריו, היקף הציטוטים בקורפוס, מסורות בעל-פה (עד 1932) וביוגרפיה מספאריא."}
      </p>

      <TopicsCategoryFilterBar
        uiLang={uiLang}
        ariaLabel={dict.dynastyFilterCourtAria}
        totalCount={searchFilteredMasters.length}
        options={filterOptions}
        activeId={params.activeCat}
        onSelect={(id) => {
          params.setActiveCat(id);
          if (id !== null) collapseState.expandSection(`dyn-${params.groupBy}-${id}`);
        }}
        collapseState={collapseState}
        groupOptions={groupOptions}
        activeGroupId={params.groupBy}
        onSelectGroup={params.setGroupBy}
        dataTestId="dynasty"
      />

      {groups.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.dynastyNoMatches}
        </p>
      ) : (
        <div className="dynasty-court-groups">
          {groups.map((group, gIdx) => {
            const secId = `dyn-${params.groupBy}-${group.id}`;
            const hideHeader = shouldHideSingleMatchedHeader(
              groups.length,
              activeFilterLabel,
              group.label,
            );
            return (
              <CollapsibleTopicSection
                key={secId}
                id={secId}
                heading={group.label}
                count={group.masters.length}
                hideHeader={hideHeader}
                dir={dir}
                collapsed={collapseState.collapsedSections.has(secId)}
                onToggle={collapseState.toggleSection}
                marginTop={gIdx > 0 ? "0.95rem" : undefined}
              >
                <div className="dynasty-court-nodes" dir={dir}>
                  {group.masters.map((m) => {
                    const isActive = selectedMaster?.master_id === m.master_id;
                    const totalRefs = m.corpus_citation_count + m.corpus_parallel_count;
                    return (
                      <button
                        key={m.master_id}
                        type="button"
                        aria-pressed={isActive}
                        className={`dynasty-node-btn${isActive ? " active" : ""}${m.court_id === "sochatchov" ? " is-sochatchov" : ""}`}
                        onClick={() => {
                          setSelectedMasterId(m.master_id);
                        }}
                      >
                        <span className="dynasty-node-name" dir="rtl">
                          {m.name_he}
                        </span>
                        <span className="dynasty-node-years">{m.era_years}</span>
                        {totalRefs > 0 && (
                          <span className="dynasty-node-count">
                            {isEn ? `${String(totalRefs)} refs` : `${String(totalRefs)} מראי מקום`}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </CollapsibleTopicSection>
            );
          })}
        </div>
      )}

      {selectedMaster !== null && (
        <div className="dynasty-inspector" dir={dir}>
          <div className="dynasty-inspector-head">
            <div>
              <strong className="dynasty-inspector-name" dir="rtl">
                {selectedMaster.name_he}
              </strong>
              {isEn && <span className="dynasty-inspector-en"> — {selectedMaster.name_en}</span>}
              <div className="dynasty-inspector-meta">
                {isEn ? selectedMaster.title_en : selectedMaster.title_he} · {selectedMaster.era_years} · T{selectedMaster.chronology_tier}
              </div>
            </div>
            <div className="dynasty-inspector-badges">
              <span className="occ-chip">
                {courtLabelUi(uiLang, selectedMaster.court_id)}
              </span>
              <span className="occ-chip">
                {isEn
                  ? `${String(selectedMaster.corpus_citation_count)} citations`
                  : `${String(selectedMaster.corpus_citation_count)} ציטוטים`}
              </span>
              {selectedMaster.corpus_parallel_count > 0 && (
                <span className="occ-chip">
                  {isEn
                    ? `${String(selectedMaster.corpus_parallel_count)} parallels`
                    : `${String(selectedMaster.corpus_parallel_count)} מקבילות`}
                </span>
              )}
            </div>
          </div>

          <p className="dynasty-inspector-bio">
            {isEn ? selectedMaster.bio_short_en : selectedMaster.bio_short_he}
          </p>

          {selectedMaster.key_works_he.length > 0 && (
            <div className="dynasty-works-row">
              <span className="era-block-label">
                {isEn ? "Key Works:" : "חיבורים מרכזיים:"}
              </span>
              {selectedMaster.key_works_he.map((w) => (
                <span key={w} className="occ-chip" dir="rtl">
                  {w}
                </span>
              ))}
            </div>
          )}

          {selectedMaster.sample_maamar_ids.length > 0 && (
            <div className="dynasty-samples-row">
              <span className="era-block-label">
                {isEn ? "Discourses in Corpus:" : "מאמרים לדוגמה בקורפוס:"}
              </span>
              <div className="dynasty-sample-links">
                {selectedMaster.sample_maamar_ids.map((mid) => {
                  const te = tocById[mid];
                  const href = actions.buildMaamarUrl?.(mid) ?? `/maamar/${encodeURIComponent(mid)}`;
                  const secSlug = te?.section_id ?? mid.split("-")[0] ?? mid;
                  const secLbl = sectionTitleUi(uiLang, secSlug, te?.section_title_he ?? "");
                  const yrLbl =
                    te !== undefined
                      ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                      : "";
                  const label = yrLbl !== "" ? `${secLbl} · ${yrLbl}` : secLbl;
                  return (
                    <a key={mid} className="subtle-btn" href={href}>
                      {label}
                    </a>
                  );
                })}
              </div>
            </div>
          )}

          {relatedOral.length > 0 && (
            <div className="dynasty-oral-list">
              {relatedOral.map((note) => (
                <div key={note.note_id} className="oral-tradition-slip">
                  <div className="oral-slip-head">
                    <strong>{isEn ? note.title_en : note.title_he}</strong>
                    <span className="oral-reliability-badge">
                      {isEn
                        ? `Oral Tradition · ${String(note.printed_year_ce)}`
                        : `מסורת בעל-פה · ${String(note.printed_year_ce)}`}
                    </span>
                  </div>
                  <p className="oral-slip-body">{isEn ? note.summary_en : note.summary_he}</p>
                  <div className="oral-slip-source">
                    {isEn ? note.printed_source_en : note.printed_source_he}
                  </div>
                </div>
              ))}
            </div>
          )}

          {liveSlug !== "" && (
            <div className="dynasty-sefaria-live">
              {!shouldFetchLive ? (
                <button
                  type="button"
                  className="subtle-btn"
                  onClick={() => {
                    setLiveTopicRequestedFor(selectedMaster.master_id);
                  }}
                >
                  {isEn ? "Load Sefaria Topic Bio" : "טען פרטים נוספים מספאריא"}
                </button>
              ) : liveTopicLoading ? (
                <span className="toc-meta-mini">
                  {isEn ? "Loading Sefaria topic..." : "טוען מספאריא..."}
                </span>
              ) : liveTopicRes?.status === "ok" ? (
                <div className="dynasty-live-card">
                  <p className="oral-slip-body" dir="auto">
                    {(isEn
                      ? liveTopicRes.topic.descriptionEn || liveTopicRes.topic.descriptionHe
                      : liveTopicRes.topic.descriptionHe || liveTopicRes.topic.descriptionEn) ||
                      (isEn ? "Topic found on Sefaria." : "הערך נמצא בספאריא.")}
                  </p>
                  {safeHttpUrl(liveTopicRes.topic.sefariaUrl) !== "" && (
                    <a
                      className="ext-link"
                      href={safeHttpUrl(liveTopicRes.topic.sefariaUrl)}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {isEn ? "Open on Sefaria" : "פתח בספאריא"} <ExternalLinkIcon size={11} />
                    </a>
                  )}
                </div>
              ) : (
                <span className="toc-meta-mini">
                  {isEn
                    ? "Sefaria topic lookup unavailable offline."
                    : "שירות ספאריא אינו זמין כעת (מצב לא-מקוון)."}
                </span>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
});
