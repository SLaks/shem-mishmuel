import { useQuery } from "@tanstack/react-query";
import { memo, useMemo, useState, type ReactNode } from "react";
import { biureiMusagimQueryOptions, hasDataModule } from "../../data/queries.ts";
import { getUiDir, sectionTitleUi, yearDisplayUi } from "../../i18n/strings.ts";
import {
  MUSAG_DOMAIN_META,
  filterMusagim,
  type BiureiMusagimDocument,
  type MusagDomain,
} from "../../lib/biureiMusagim.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { intToGematria } from "../../utils/format.ts";

const ALL_DOMAINS: readonly (MusagDomain | "all")[] = [
  "all",
  "kabbalah",
  "chassidus",
  "lomdus",
  "avodah",
  "machshavah",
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
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";

  const [domain, setDomain] = useState<MusagDomain | "all">("all");
  const [expandedId, setExpandedId] = useState<string>("");

  const path = manifest?.entrypoints.biurei_musagim ?? "data/indexes/biurei_musagim.json";
  const hasFile = hasDataModule(path);

  const { data: doc } = useQuery({
    ...biureiMusagimQueryOptions<BiureiMusagimDocument>(path),
    enabled: hasFile,
  });

  const filtered = useMemo(
    () => filterMusagim(doc, searchQuery, domain),
    [doc, searchQuery, domain],
  );

  if (doc === undefined || doc.musagim.length === 0) return null;

  return (
    <section
      className="musagim-browser-section"
      aria-label={isEn ? "Biurei Musagim — Concept Primers" : "ביאורי מושגים בקבלה, חסידות ולמדנות"}
      dir={dir}
    >
      <div className="musagim-browser-head">
        <div>
          <h3 className="dynasty-title">
            {isEn
              ? `Biurei Musagim — Concept Primers (${String(filtered.length)})`
              : `ביאורי מושגים — מפתח יסודות (${String(filtered.length)})`}
          </h3>
          <p className="dynasty-sub">
            {isEn
              ? "Two-level primers: Plain Intuition & Sochatchov angle paired with classical root sources."
              : "ביאור דו-שכבתי: הבנה פשוטה וזווית סוכטשוב לצד מקורות השורש הקלאסיים ומראי מקום בקורפוס."}
          </p>
        </div>
        <div className="musagim-domain-pills" role="group" aria-label={isEn ? "Filter primers by domain" : "סנן מושגים לפי תחום"} dir={dir}>
          {ALL_DOMAINS.map((dom) => {
            const lbl =
              dom === "all"
                ? isEn
                  ? "All"
                  : "הכל"
                : isEn
                  ? MUSAG_DOMAIN_META[dom].labelEn
                  : MUSAG_DOMAIN_META[dom].labelHe;
            return (
              <button
                key={dom}
                type="button"
                aria-pressed={domain === dom}
                className={`prefs-opt-btn${domain === dom ? " active" : ""}`}
                onClick={() => {
                  setDomain(dom);
                }}
              >
                {lbl}
              </button>
            );
          })}
        </div>
      </div>

      <div className="musagim-cards-grid">
        {filtered.map((m) => {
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
                            te?.year_he ?? occ.year_he ?? "",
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
    </section>
  );
});
