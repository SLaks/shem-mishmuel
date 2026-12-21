import { queryOptions, useQuery } from "@tanstack/react-query";
import { memo, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { eraAndLineageQueryOptions, hasDataModule } from "../../data/queries.ts";
import {
  courtLabelUi,
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import type { EraAndLineageDocument } from "../../lib/biureiMusagim.ts";
import { defaultSefariaLookupClient } from "../../lib/sefariaLookup.ts";
import {
  pushTransientPopupPopHandler,
  unregisterTransientPopupPopHandler,
} from "../../reader/popoverStore.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { handleMaamarChipClick } from "./chipPopupHandlers.ts";
import { CloseIcon, ExternalLinkIcon } from "./Icons.tsx";

export interface DynastyMasterPopupProps {
  readonly masterId: string;
  readonly anchorEl: HTMLElement | null;
  readonly zIndex?: number | undefined;
  readonly isTopmost?: boolean | undefined;
  readonly onClose: () => void;
}

const POPUP_ID = "dynasty-master-popup";

export const DynastyMasterPopup = memo(function DynastyMasterPopup({
  masterId,
  anchorEl,
  zIndex,
  isTopmost = true,
  onClose,
}: DynastyMasterPopupProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const tocById = useAppSelector((s) => s.tocById);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";

  const dialogRef = useRef<HTMLElement | null>(null);
  const [liveTopicRequestedFor, setLiveTopicRequestedFor] = useState<string>("");

  const path = manifest?.entrypoints.era_and_lineage ?? "data/indexes/era_and_lineage.json";
  const hasFile = hasDataModule(path);

  const { data: doc, isLoading } = useQuery({
    ...eraAndLineageQueryOptions<EraAndLineageDocument>(path),
    enabled: hasFile,
  });

  const master = useMemo(
    () => doc?.masters.find((m) => m.master_id === masterId) ?? null,
    [doc, masterId],
  );

  const relatedOral = useMemo(() => {
    if (master === null || doc === undefined) return [];
    return doc.oral_traditions.filter((o) => o.master_id === master.master_id);
  }, [doc, master]);

  const liveSlug = master?.sefaria_topic_slug ?? "";
  const shouldFetchLive =
    liveSlug !== "" && liveTopicRequestedFor === master?.master_id;

  const { data: liveTopicRes, isLoading: liveTopicLoading } = useQuery({
    ...queryOptions({
      queryKey: ["sefariaTopicBio", liveSlug] as const,
      queryFn: ({ signal }) => defaultSefariaLookupClient.lookupTopic(liveSlug, { signal }),
    }),
    enabled: shouldFetchLive,
  });

  // Register LIFO Escape handler so Escape pops this card before underlying modals/slips
  useEffect(() => {
    pushTransientPopupPopHandler(POPUP_ID, () => {
      onClose();
      anchorEl?.focus({ preventScroll: true });
      return true;
    });
    return () => {
      unregisterTransientPopupPopHandler(POPUP_ID);
    };
  }, [anchorEl, onClose]);

  useEffect(() => {
    dialogRef.current?.focus({ preventScroll: true });
  }, [masterId]);

  const closeAndRestore = (): void => {
    onClose();
    anchorEl?.focus({ preventScroll: true });
  };

  if (typeof document === "undefined") return null;

  const dynastyHref = actions.buildTopicsUrl?.("dynasty", "") ?? "/topics/dynasty";

  const overlay = (
    <div
      className="dynasty-popup-backdrop"
      style={zIndex !== undefined ? { zIndex } : undefined}
      onPointerDown={(e) => {
        if (!isTopmost) return;
        if (e.target === e.currentTarget) {
          closeAndRestore();
        }
      }}
    >
      <aside
        ref={dialogRef}
        id={POPUP_ID}
        role="dialog"
        aria-modal={isTopmost}
        aria-labelledby="dynasty-master-popup-title"
        data-dynasty-popup-root="1"
        tabIndex={-1}
        className="dynasty-inspector dynasty-master-popup"
        dir={dir}
      >
        <div className="dynasty-inspector-head">
          <div>
            {master !== null ? (
              <>
                <strong
                  id="dynasty-master-popup-title"
                  className="dynasty-inspector-name"
                  dir="rtl"
                >
                  {master.name_he}
                </strong>
                {isEn && (
                  <span className="dynasty-inspector-en"> — {master.name_en}</span>
                )}
                <div className="dynasty-inspector-meta">
                  {isEn ? master.title_en : master.title_he} · {master.era_years} · T
                  {master.chronology_tier}
                </div>
              </>
            ) : (
              <strong id="dynasty-master-popup-title" className="dynasty-inspector-name">
                {isLoading
                  ? isEn
                    ? "Loading master profile…"
                    : "טוען כרטיס אדמו״ר…"
                  : isEn
                    ? "Master Profile"
                    : "כרטיס אדמו״ר"}
              </strong>
            )}
          </div>
          <div className="dynasty-popup-head-actions">
            {master !== null && (
              <div className="dynasty-inspector-badges">
                <span className="occ-chip">
                  {courtLabelUi(uiLang, master.court_id)}
                </span>
                <span className="occ-chip">
                  {isEn
                    ? `${String(master.corpus_citation_count)} citations`
                    : `${String(master.corpus_citation_count)} ציטוטים`}
                </span>
                {master.corpus_parallel_count > 0 && (
                  <span className="occ-chip">
                    {isEn
                      ? `${String(master.corpus_parallel_count)} parallels`
                      : `${String(master.corpus_parallel_count)} מקבילות`}
                  </span>
                )}
              </div>
            )}
            <button
              type="button"
              className="seg-tool-btn"
              aria-label={dict.closeAria}
              title={dict.closeAria}
              onClick={closeAndRestore}
            >
              <CloseIcon size={14} />
            </button>
          </div>
        </div>

        {master !== null && (
          <>
            <p className="dynasty-inspector-bio">
              {isEn ? master.bio_short_en : master.bio_short_he}
            </p>

            {master.key_works_he.length > 0 && (
              <div className="dynasty-works-row">
                <span className="era-block-label">
                  {isEn ? "Key Works:" : "חיבורים מרכזיים:"}
                </span>
                {master.key_works_he.map((w) => {
                  const href =
                    actions.buildSourcesUrl?.("all", w) ??
                    `/sources?q=${encodeURIComponent(w)}`;
                  return (
                    <a
                      key={w}
                      className="occ-chip filter-chip-btn"
                      href={href}
                      dir="rtl"
                      onClick={onClose}
                    >
                      {w}
                    </a>
                  );
                })}
              </div>
            )}

            {master.sample_maamar_ids.length > 0 && (
              <div className="dynasty-samples-row">
                <span className="era-block-label">
                  {isEn ? "Discourses in Corpus:" : "מאמרים לדוגמה בקורפוס:"}
                </span>
                <div className="dynasty-sample-links">
                  {master.sample_maamar_ids.map((mid) => {
                    const te = tocById[mid];
                    const href =
                      actions.buildMaamarUrl?.(mid) ?? `/maamar/${encodeURIComponent(mid)}`;
                    const secSlug = te?.section_id ?? mid.split("-")[0] ?? mid;
                    const secLbl = sectionTitleUi(uiLang, secSlug, te?.section_title_he ?? "");
                    const yrLbl =
                      te !== undefined
                        ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                        : "";
                    const label = yrLbl !== "" ? `${secLbl} · ${yrLbl}` : secLbl;
                    return (
                      <a
                        key={mid}
                        className="subtle-btn"
                        href={href}
                        aria-haspopup="dialog"
                        onClick={(e) => {
                          handleMaamarChipClick(e, {
                            id: `dynasty-sample:${mid}`,
                            maamarId: mid,
                            labelHe: te?.header_he ?? label,
                            subLabelHe: label,
                            href,
                          });
                        }}
                      >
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
                    <p className="oral-slip-body">
                      {isEn ? note.summary_en : note.summary_he}
                    </p>
                    <div className="oral-slip-source">
                      {isEn ? note.printed_source_en : note.printed_source_he}
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="dynasty-popup-footer" dir={dir}>
              {liveSlug !== "" && (
                <div className="dynasty-sefaria-live">
                  {!shouldFetchLive ? (
                    <button
                      type="button"
                      className="subtle-btn"
                      onClick={() => {
                        setLiveTopicRequestedFor(master.master_id);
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
                          {isEn ? "Open on Sefaria" : "פתח בספאריא"}{" "}
                          <ExternalLinkIcon size={11} />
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

              <a className="subtle-btn" href={dynastyHref} onClick={onClose}>
                {dict.subtabDynasty}
              </a>
            </div>
          </>
        )}
      </aside>
    </div>
  );

  return createPortal(overlay, document.body);
});
