import { memo, type ReactNode } from "react";
import type { Highlight, SegmentNote } from "../../../study-store.js";
import { formatRefUi } from "../../../ui-helpers.js";
import {
  ROLE_LABELS,
  getUiDir,
  getUiStrings,
  streamLabelUi,
} from "../../i18n/strings.ts";
import type { NumberedCitation } from "../../reader/makorSegments.ts";
import type {
  Parallel,
  PinnedStudyPane,
  ReadingLensLevel,
  Segment,
  SelfRef,
  SharedStandoffAnnotation,
  StudyMode,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import { intToGematria, safeHttpUrl } from "../../utils/format.ts";
import {
  BookmarkIcon,
  CloseIcon,
  CopyIcon,
  ExternalLinkIcon,
  FlagIcon,
  NoteIcon,
} from "../common/Icons.tsx";
import { LabeledHebrewCard } from "../common/LabeledHebrewCard.tsx";
import { SegmentMakor } from "./SegmentMakor.tsx";
import { SegmentNotes } from "./SegmentNotes.tsx";

export interface SegmentCardProps {
  readonly maamarId: string;
  readonly segment: Segment;
  readonly citations: readonly NumberedCitation[];
  readonly selfRefs: readonly SelfRef[];
  readonly tier2Pars: readonly Parallel[];
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly studyMode: StudyMode;
  readonly readingLens: ReadingLensLevel;
  readonly showInlineSubheadings: boolean;
  readonly pivotRanges?: readonly { readonly start: number; readonly end: number }[];
  readonly inlinePopins?: readonly PinnedStudyPane[];
  readonly sharedAnnotations?: readonly SharedStandoffAnnotation[];
  readonly showNikud: boolean;
  readonly showPunct: boolean;
  readonly opened: boolean;
  readonly hlClass: string;
  readonly isActiveSeg: boolean;
  readonly activeSubSegIndex: number | null;
  readonly isBookmarked: boolean;
  readonly mistakeCount: number;
  readonly note: SegmentNote | null;
  readonly isNoteOpen: boolean;
  readonly highlights: readonly Highlight[];
  readonly segHref: string;
  readonly buildCitHref: (cit: NumberedCitation, anchorIdx: number) => string;
  readonly buildSubCitHref: (
    subIndex: number,
  ) => (cit: NumberedCitation, anchorIdx: number) => string;
  readonly buildSelfRefHref: (sr: SelfRef, segIndex: number) => string;
  readonly buildParallelHref: (par: Parallel) => string;
  readonly onRevealSeg: (segIndex: number) => void;
  readonly onToggleBookmark: (segIndex: number) => void;
  readonly onToggleNoteOpen: (segIndex: number) => void;
  readonly onSaveNote: (segIndex: number, text: string) => void;
  readonly onDeleteNote: (segIndex: number) => void;
  readonly onCancelNote: (segIndex: number) => void;
  readonly onRemoveHighlight: (segIndex: number, text: string) => void;
  readonly onCopySeg: (rawText: string, segIndex: number) => void;
  readonly onReportSeg: (segIndex: number) => void;
  readonly onUnpinPopin?: (paneId: string, segIndex: number) => void;
}

export const SegmentCard = memo(function SegmentCard({
  segment,
  citations,
  selfRefs,
  tier2Pars,
  tocById,
  uiLang,
  studyMode,
  readingLens,
  showInlineSubheadings,
  pivotRanges,
  inlinePopins,
  sharedAnnotations,
  showNikud,
  showPunct,
  opened,
  hlClass,
  isActiveSeg,
  activeSubSegIndex,
  isBookmarked,
  mistakeCount,
  note,
  isNoteOpen,
  highlights,
  segHref,
  buildCitHref,
  buildSubCitHref,
  buildSelfRefHref,
  buildParallelHref,
  onRevealSeg,
  onToggleBookmark,
  onToggleNoteOpen,
  onSaveNote,
  onDeleteNote,
  onCancelNote,
  onRemoveHighlight,
  onCopySeg,
  onReportSeg,
  onUnpinPopin,
}: SegmentCardProps): ReactNode {
  const sIdx = segment.seg_index;
  const isYearHdr =
    segment.discourse_role === "year_header" && segment.source_raw.length < 40;
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const roleMap = ROLE_LABELS[uiLang];

  const subSegs =
    !isYearHdr &&
    showPunct &&
    segment.editorial?.sub_segments !== undefined &&
    segment.editorial.sub_segments.length >= 2
      ? segment.editorial.sub_segments
      : null;

  const segNumDisplay = uiLang === "en" ? `Seg. ${String(sIdx)}` : intToGematria(sIdx);
  const segGematriaDisplay = intToGematria(sIdx);
  const marginVisClass = isYearHdr || !opened ? " margin-hidden" : "";
  const segRole = segment.discourse_role ?? "";
  const segRoleLabel = roleMap[segRole] ?? segRole;
  const glosses = segment.glosses_he ?? [];
  const kinyanPrompt = segment.kinyan_prompt_he ?? "";
  const hasRevealableNotes =
    (segment.step_he !== undefined && segment.step_he !== "") ||
    glosses.length > 0 ||
    (subSegs?.some((x) => x.step_he !== undefined && x.step_he !== "") ?? false);

  const passageSection =
    subSegs !== null ? (
      <div className="sub-segments-list">
        {subSegs.map((sub, subIdx) => {
          const isActiveSub =
            isActiveSeg && activeSubSegIndex === sub.sub_index;
          const stepText = (
            sub.step_he ??
            (subIdx === 0 ? segment.step_he : "") ??
            ""
          ).trim();
          const showSubheading =
            !isYearHdr && opened && showInlineSubheadings && stepText !== "";
          return (
            <div
              key={sub.sub_index}
              id={`seg-${String(sIdx)}-${String(sub.sub_index)}`}
              className={`sub-segment-block${isActiveSub ? " is-active-seg" : ""}`}
              data-seg={sIdx}
              data-sub={sub.sub_index}
            >
              <div className={`para-with-margin${marginVisClass}`} dir="rtl">
                <div className="para-main-col">
                  {showSubheading && (
                    <div
                      className="inline-step-subheading"
                      data-inline-step="1"
                      dir="rtl"
                    >
                      {stepText}
                    </div>
                  )}
                  <SegmentMakor
                    segment={segment}
                    citations={citations}
                    selfRefs={selfRefs}
                    showNikud={showNikud}
                    showPunct={showPunct}
                    rangeStart={sub.raw_start}
                    rangeEnd={sub.raw_end}
                    tocById={tocById}
                    buildCitHref={buildSubCitHref(sub.sub_index)}
                    buildSelfRefHref={buildSelfRefHref}
                    {...(pivotRanges !== undefined ? { pivotRanges } : {})}
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>
    ) : (
      <div className={`para-with-margin${marginVisClass}`} dir="rtl">
        <div className="para-main-col">
          {!isYearHdr &&
            opened &&
            showInlineSubheadings &&
            (segment.step_he ?? "").trim() !== "" && (
              <div
                className="inline-step-subheading"
                data-inline-step="1"
                dir="rtl"
              >
                {(segment.step_he ?? "").trim()}
              </div>
            )}
          <SegmentMakor
            segment={segment}
            citations={citations}
            selfRefs={selfRefs}
            showNikud={showNikud}
            showPunct={showPunct}
            rangeStart={0}
            rangeEnd={segment.source_raw.length}
            tocById={tocById}
            buildCitHref={buildCitHref}
            buildSelfRefHref={buildSelfRefHref}
            {...(pivotRanges !== undefined ? { pivotRanges } : {})}
          />
        </div>
      </div>
    );

  const segBlockActive = isActiveSeg && activeSubSegIndex === null;
  const hasSharedLayer = (sharedAnnotations?.length ?? 0) > 0;
  const sefariaSegSlug = (segment.sefaria_segment_ref ?? "")
    .replace(/ /g, "_")
    .replace(/:/g, ".");

  return (
    <div
      id={`seg-${String(sIdx)}`}
      data-seg={sIdx}
      className={`segment-block ${isYearHdr ? "is-year-header" : ""} ${hlClass}${segBlockActive ? " is-active-seg" : ""}${hasSharedLayer ? " has-shared-layer" : ""}`}
      role={isYearHdr ? undefined : "region"}
      aria-label={
        isYearHdr
          ? undefined
          : uiLang === "en"
            ? `Segment ${String(sIdx)}`
            : `אות ${segGematriaDisplay}`
      }
    >
      {!isYearHdr && (
        <div className="segment-gutter" dir={dir}>
          <a
            className="seg-num-pill"
            dir={dir}
            href={segHref}
            title={dict.segPermalinkTitle(segGematriaDisplay, sIdx)}
          >
            <span className="seg-gematria" dir={dir}>
              {segNumDisplay}
            </span>
            <span className="seg-role-tag" dir={dir}>
              {segRoleLabel}
            </span>
          </a>

          <div className="seg-gutter-tools no-print" dir={dir}>
            <button
              type="button"
              className={`seg-tool-btn${isBookmarked ? " active" : ""}`}
              data-bookmark-seg={sIdx}
              aria-pressed={isBookmarked}
              title={dict.bookmarkBtn}
              aria-label={dict.bookmarkBtn}
              onClick={() => { onToggleBookmark(sIdx); }}
            >
              <BookmarkIcon size={15} />
            </button>
            <button
              type="button"
              className={`seg-tool-btn${note !== null || isNoteOpen ? " active" : ""}`}
              data-toggle-note-seg={sIdx}
              title={dict.personalNoteBtn}
              aria-label={dict.personalNoteBtn}
              onClick={() => { onToggleNoteOpen(sIdx); }}
            >
              <NoteIcon size={15} />
            </button>
            <button
              type="button"
              className="seg-tool-btn"
              data-copy-seg={sIdx}
              title={dict.copyWithCitBtn}
              aria-label={dict.copyWithCitBtn}
              onClick={() => { onCopySeg(segment.source_nikud ?? segment.source_raw, sIdx); }
              }
            >
              <CopyIcon size={15} />
            </button>
            <button
              type="button"
              className={`seg-tool-btn${mistakeCount > 0 ? " active" : ""}`}
              data-report-seg={sIdx}
              title={dict.reportMistakeSegBtn}
              aria-label={dict.reportMistakeSegBtn}
              onClick={() => { onReportSeg(sIdx); }}
            >
              <FlagIcon size={15} />
            </button>
          </div>

          {sefariaSegSlug !== "" && (
            <a
              className="ext-link no-print"
              dir={dir}
              style={{ fontSize: "var(--fs-micro)" }}
              href={`https://www.sefaria.org/${sefariaSegSlug}`}
              target="_blank"
              rel="noopener noreferrer"
              title={dict.sefariaSegTitle}
            >
              {dict.sefariaSegLink.replace(/\s*↗$/, "")}
              <ExternalLinkIcon size={12} />
            </a>
          )}
        </div>
      )}

      {!isYearHdr && studyMode === "kinyan" && kinyanPrompt !== "" ? (
        opened ? (
          <>
            <LabeledHebrewCard
              cardClass="kinyan-prompt-banner"
              labelText={dict.kinyanSegPromptPrefix}
              uiLang={uiLang}
            >
              {kinyanPrompt}
            </LabeledHebrewCard>
            {passageSection}
          </>
        ) : (
          <>
            {passageSection}
            <LabeledHebrewCard
              cardClass="kinyan-prompt-banner"
              labelText={dict.kinyanSegPromptPrefix}
              uiLang={uiLang}
            >
              {kinyanPrompt}
            </LabeledHebrewCard>
          </>
        )
      ) : (
        passageSection
      )}

      {!isYearHdr && !opened && hasRevealableNotes && (
        <div className="no-print" dir={dir} style={{ marginTop: "0.45rem" }}>
          <button
            type="button"
            className="subtle-btn"
            dir={dir}
            data-reveal={`seg-${String(sIdx)}`}
            onClick={() => { onRevealSeg(sIdx); }}
          >
            {studyMode === "kinyan" ? dict.revealSegBiur : dict.openSegBiur}
          </button>
        </div>
      )}

      {!isYearHdr && readingLens >= 3 && tier2Pars.length > 0 && (
        <div className="ayen-od-strip no-print" dir={dir}>
          <span className="ayen-od-label" dir={dir}>
            {dict.ayenOdLabel}
          </span>
          <div className="ayen-od-links">
            {tier2Pars.map((p, idx) => {
              const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
              const slbl = streamLabelUi(uiLang, p.target_work);
              const tip =
                p.one_line_note_he !== undefined && p.one_line_note_he !== ""
                  ? `${slbl}: ${p.one_line_note_he}`
                  : slbl;
              return (
                <span key={p.parallel_id} className="ayen-od-entry">
                  {idx > 0 && (
                    <span className="ayen-od-sep" aria-hidden="true">
                      {" · "}
                    </span>
                  )}
                  <a
                    className="ayen-od-link"
                    href={buildParallelHref(p)}
                    data-par-id={p.parallel_id}
                    title={tip}
                    dir={dir}
                  >
                    <span className="ayen-od-stream">{slbl} ·</span>{" "}
                    <bdi dir="rtl">{pRefUi}</bdi>
                  </a>
                </span>
              );
            })}
          </div>
        </div>
      )}

      {!isYearHdr && (inlinePopins?.length ?? 0) > 0 && (
        <div className="inline-popin-list no-print" dir="rtl">
          {(inlinePopins ?? []).map((pop) => {
            const extUrl = safeHttpUrl(pop.externalUrl);
            return (
              <div key={pop.id} className="inline-popin-card" dir={dir}>
                <div className="inline-popin-head" dir={dir}>
                  <strong dir="rtl">{pop.titleHe}</strong>
                  <div style={{ display: "inline-flex", gap: "0.35rem", alignItems: "center" }}>
                    {extUrl !== "" && (
                      <a
                        className="ext-link"
                        href={extUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {dict.slipOpenSefariaShort} <ExternalLinkIcon size={11} />
                      </a>
                    )}
                    <button
                      type="button"
                      className="seg-tool-btn"
                      title={dict.unpinPopinBtn}
                      aria-label={dict.unpinPopinBtn}
                      onClick={() => onUnpinPopin?.(pop.id, sIdx)}
                    >
                      <CloseIcon size={13} />
                    </button>
                  </div>
                </div>
                <div className="inline-popin-excerpt" dir="rtl">
                  {pop.excerptHe}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {!isYearHdr && hasSharedLayer && (
        <div className="shared-standoff-list no-print" dir="rtl">
          {(sharedAnnotations ?? []).map((ann, idx) => (
            <div key={`sh-${String(sIdx)}-${String(idx)}`} className="shared-standoff-chip">
              {ann.exact !== "" && <q>{ann.exact}</q>}
              {ann.note !== undefined && ann.note !== "" && (
                <span> — {ann.note}</span>
              )}
            </div>
          ))}
        </div>
      )}

      {!isYearHdr && (
        <SegmentNotes
          segIndex={sIdx}
          uiLang={uiLang}
          highlights={highlights}
          note={note}
          isNoteOpen={isNoteOpen}
          onRemoveHighlight={onRemoveHighlight}
          onToggleNoteOpen={onToggleNoteOpen}
          onSaveNote={onSaveNote}
          onDeleteNote={onDeleteNote}
          onCancelNote={onCancelNote}
        />
      )}
    </div>
  );
});
