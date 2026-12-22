import { useQuery } from "@tanstack/react-query";
import { memo, useEffect, type ReactNode } from "react";
import { eraAndLineageQueryOptions, hasDataModule } from "../../data/queries.ts";
import { formatHebrewYearDisplay, getUiDir } from "../../i18n/strings.ts";
import type { EraAndLineageDocument, HistoricalEraId } from "../../lib/biureiMusagim.ts";
import { useAppSelector } from "../../state/appBridge.ts";
import { CloseIcon } from "../common/Icons.tsx";

export interface EraContextPopoverProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly eraId: string;
  readonly yearNumeric: number;
  readonly sectionId: string;
}

export const EraContextPopover = memo(function EraContextPopover({
  open,
  onClose,
  eraId,
  yearNumeric,
  sectionId,
}: EraContextPopoverProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const activeModal = useAppSelector((s) => s.activeModalType);
  const wordLookupTarget = useAppSelector((s) => s.wordLookupTarget);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";

  const path = manifest?.entrypoints.era_and_lineage ?? "data/indexes/era_and_lineage.json";
  const hasFile = hasDataModule(path);

  const { data: doc, isLoading } = useQuery({
    ...eraAndLineageQueryOptions<EraAndLineageDocument>(path),
    enabled: open && hasFile,
  });

  useEffect(() => {
    if (!open) return;
    const onKey = (ev: KeyboardEvent): void => {
      if (ev.key !== "Escape") return;
      // Yield to any foreground modal, slip, word lookup, or drawer
      if (
        activeModal !== null ||
        wordLookupTarget !== null ||
        document.getElementById("citation-slip") !== null ||
        document.getElementById("source-drawer")?.classList.contains("open") === true
      ) {
        return;
      }
      onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [open, onClose, activeModal, wordLookupTarget]);

  if (!open) return null;

  const eraCard = doc?.eras.find((e) => e.era_id === (eraId as HistoricalEraId));
  const milestone = doc?.year_milestones.find((ym) => ym.year_numeric === yearNumeric);
  const oralNotes = (doc?.oral_traditions ?? []).filter(
    (note) =>
      note.related_era_ids.includes(eraId as HistoricalEraId) ||
      note.related_section_ids.includes(sectionId),
  );

  return (
    <aside
      id="era-context-card"
      className="era-context-card no-print"
      role="dialog"
      aria-label={isEn ? "Sochatchov-WWI Historical Context" : "רקע היסטורי — סוכטשוב, לודז׳ ואוטבוצק"}
      dir={dir}
    >
      <div className="era-context-header">
        <div>
          <div className="era-context-kicker">
            {eraCard !== undefined
              ? isEn
                ? `${eraCard.location_en} · ${formatHebrewYearDisplay(eraCard.year_range_he)} (${eraCard.year_range_ce})`
                : `${eraCard.location_he} · ${formatHebrewYearDisplay(eraCard.year_range_he)}`
              : isEn
                ? "Historical Era"
                : "רקע התקופה"}
          </div>
          <h3 className="era-context-title">
            {eraCard !== undefined
              ? isEn
                ? eraCard.title_en
                : eraCard.title_he
              : isEn
                ? "Historical Context"
                : "הקשר היסטורי"}
          </h3>
        </div>
        <button
          type="button"
          className="seg-tool-btn"
          aria-label={isEn ? "Close historical context" : "סגור רקע היסטורי"}
          onClick={onClose}
        >
          <CloseIcon size={14} />
        </button>
      </div>

      {isLoading && (
        <p className="toc-meta-mini" dir={dir}>
          {isEn ? "Loading historical context..." : "טוען רקע היסטורי..."}
        </p>
      )}

      {milestone !== undefined && (
        <div className="era-milestone-banner" dir={dir}>
          <div className="era-milestone-year">
            {isEn
              ? `${formatHebrewYearDisplay(milestone.year_he)} (${String(milestone.year_ce)}) · ${milestone.location_en}`
              : `שנת ${formatHebrewYearDisplay(milestone.year_he)} (${String(milestone.year_ce)}) · ${milestone.location_he}`}
          </div>
          <strong className="era-milestone-head">
            {isEn ? milestone.headline_en : milestone.headline_he}
          </strong>
          <p className="era-milestone-body">
            {isEn ? milestone.summary_en : milestone.summary_he}
          </p>
        </div>
      )}

      {eraCard !== undefined && (
        <div className="era-context-columns" dir={dir}>
          <div className="era-context-block">
            <div className="era-block-label">
              {isEn ? "Historical Setting" : "רקע היסטורי"}
            </div>
            <p>{isEn ? eraCard.historical_context_en : eraCard.historical_context_he}</p>
          </div>
          <div className="era-context-block">
            <div className="era-block-label">
              {isEn ? "Intellectual & Thematic Shift" : "דגש עיוני בתקופה זו"}
            </div>
            <p>{isEn ? eraCard.intellectual_shift_en : eraCard.intellectual_shift_he}</p>
          </div>
        </div>
      )}

      {oralNotes.length > 0 && (
        <div className="era-oral-section" dir={dir}>
          <div className="era-block-label">
            {isEn
              ? "Sourced Oral Traditions (Pre-1932 Print)"
              : "מסורות בעל-פה מבית קוצק וסוכטשוב (מקור מודפס עד 1932)"}
          </div>
          {oralNotes.slice(0, 2).map((note) => (
            <div key={note.note_id} className="oral-tradition-slip">
              <div className="oral-slip-head">
                <strong>{isEn ? note.title_en : note.title_he}</strong>
                <span className="oral-reliability-badge">
                  {isEn ? `Oral Tradition · ${String(note.printed_year_ce)}` : `מסורת בעל-פה · ${String(note.printed_year_ce)}`}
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
    </aside>
  );
});
