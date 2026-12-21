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
import { useCollapsibleCategories } from "./topicsGroupingHelpers.ts";
import {
  CollapsibleTopicSection,
  TopicsCategoryFilterBar,
  type CategoryFilterOption,
} from "./topicsSectionPrimitives.tsx";

const DOMAIN_ORDER: readonly MusagDomain[] = [
  "kabbalah",
  "chassidus",
  "avodah",
  "machshavah",
  "lomdus",
];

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

  const [domain, setDomain] = useState<MusagDomain | null>(null);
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

  const filterOptions = useMemo<readonly CategoryFilterOption[]>(() => {
    const counts = new Map<MusagDomain, number>();
    for (const m of searchFiltered) {
      counts.set(m.domain, (counts.get(m.domain) ?? 0) + 1);
    }
    return DOMAIN_ORDER.map((dom) => ({
      id: dom,
      label: isEn ? MUSAG_DOMAIN_META[dom].labelEn : MUSAG_DOMAIN_META[dom].labelHe,
      count: counts.get(dom) ?? 0,
    })).filter((opt) => opt.count > 0 || domain === opt.id);
  }, [domain, isEn, searchFiltered]);

  const grouped = useMemo(() => {
    const map = new Map<MusagDomain, BiurMusagEntry[]>();
    for (const m of searchFiltered) {
      if (domain !== null && m.domain !== domain) continue;
      const list = map.get(m.domain) ?? [];
      list.push(m);
      map.set(m.domain, list);
    }
    return DOMAIN_ORDER.map((dom) => ({
      domain: dom,
      label: isEn ? MUSAG_DOMAIN_META[dom].labelEn : MUSAG_DOMAIN_META[dom].labelHe,
      items: map.get(dom) ?? [],
    })).filter((g) => g.items.length > 0);
  }, [domain, isEn, searchFiltered]);

  const sectionIds = useMemo(
    () => grouped.map((g) => `primer-${g.domain}`),
    [grouped],
  );
  const collapseState = useCollapsibleCategories(sectionIds, "primers");

  if (doc === undefined || doc.musagim.length === 0) return null;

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
        ariaLabel={isEn ? "Filter primers by domain" : "סנן מושגים לפי תחום"}
        totalCount={searchFiltered.length}
        options={filterOptions}
        activeId={domain}
        onSelect={(id) => {
          const next = id !== null && DOMAIN_ORDER.includes(id as MusagDomain)
            ? (id as MusagDomain)
            : null;
          setDomain(next);
          if (next !== null) collapseState.expandSection(`primer-${next}`);
        }}
        collapseState={collapseState}
        dataTestId="primers"
      />

      {grouped.length === 0 ? (
        <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
          {dict.noTopicsFound}
        </p>
      ) : (
        grouped.map((group, gIdx) => {
          const secId = `primer-${group.domain}`;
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
              <div className="musagim-cards-grid">
                {group.items.map((m) => {
                  const isOpen = expandedId === m.musag_id;
                  const domMeta = MUSAG_DOMAIN_META[m.domain];
                  return (
                    <article key={m.musag_id} className="musag-card" dir={dir}>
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
                          <span className="occ-chip">{isEn ? domMeta.labelEn : domMeta.labelHe}</span>
                          {m.corpus_count > 0 && (
                            <span className="toc-meta-mini">
                              {isEn
                                ? `${String(m.corpus_count)} in corpus`
                                : `${String(m.corpus_count)} מופעים`}
                            </span>
                          )}
                        </span>
                        <span className="musag-card-summary" style={{ display: "block" }}>
                          {isEn ? m.plain_intuition_en : m.plain_intuition_he}
                        </span>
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
                                  <strong dir="rtl">{rs.display_ref_he}</strong>{" "}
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
