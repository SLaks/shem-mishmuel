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
  Segment,
  SelfRef,
  StudyMode,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";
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
}

export const SegmentCard = memo(function SegmentCard({
  segment,
  citations,
  selfRefs,
  tier2Pars,
  tocById,
  uiLang,
  studyMode,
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
        {subSegs.map((sub) => {
          const isActiveSub =
            isActiveSeg && activeSubSegIndex === sub.sub_index;
          const marginText = (sub.step_he ?? segment.step_he ?? "").trim();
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
                  />
                </div>
                {marginText !== "" && (
                  <aside className="para-margin-gloss" dir="rtl">
                    <span className="margin-step-text">{marginText}</span>
                  </aside>
                )}
              </div>
            </div>
          );
        })}
      </div>
    ) : (
      <div className={`para-with-margin${marginVisClass}`} dir="rtl">
        <div className="para-main-col">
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
          />
        </div>
        {!isYearHdr && (segment.step_he ?? "").trim() !== "" && (
          <aside className="para-margin-gloss" dir="rtl">
            <span className="margin-step-text">{(segment.step_he ?? "").trim()}</span>
          </aside>
        )}
      </div>
    );

  const segBlockActive = isActiveSeg && activeSubSegIndex === null;
  const sefariaSegSlug = (segment.sefaria_segment_ref ?? "")
    .replace(/ /g, "_")
    .replace(/:/g, ".");

  return (
    <div
      id={`seg-${String(sIdx)}`}
      data-seg={sIdx}
      className={`segment-block ${isYearHdr ? "is-year-header" : ""} ${hlClass}${segBlockActive ? " is-active-seg" : ""}`}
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
              🔖
            </button>
            <button
              type="button"
              className={`seg-tool-btn${note !== null || isNoteOpen ? " active" : ""}`}
              data-toggle-note-seg={sIdx}
              title={dict.personalNoteBtn}
              aria-label={dict.personalNoteBtn}
              onClick={() => { onToggleNoteOpen(sIdx); }}
            >
              📝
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
              📋
            </button>
            <button
              type="button"
              className={`seg-tool-btn${mistakeCount > 0 ? " active" : ""}`}
              data-report-seg={sIdx}
              title={dict.reportMistakeSegBtn}
              aria-label={dict.reportMistakeSegBtn}
              onClick={() => { onReportSeg(sIdx); }}
            >
              🚩
            </button>
          </div>

          {sefariaSegSlug !== "" && (
            <a
              className="ext-link no-print"
              dir={dir}
              style={{ fontSize: "0.7rem" }}
              href={`https://www.sefaria.org/${sefariaSegSlug}`}
              target="_blank"
              rel="noopener noreferrer"
              title={dict.sefariaSegTitle}
            >
              {dict.sefariaSegLink}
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

      {!isYearHdr && opened && glosses.length > 0 && (
        <div className="seg-glosses-strip" dir="rtl">
          <span className="seg-glosses-label" dir={dir}>
            {dict.glossesStripLabel}
          </span>
          {glosses.map((g, idx) => (
            <span
              key={`${String(sIdx)}-g-${String(idx)}`}
              className="seg-gloss-chip"
              tabIndex={0}
              data-gloss-id={`s${String(sIdx)}-g${String(idx)}`}
            >
              <strong>{g.phrase_he}</strong> — {g.gloss_he}
            </span>
          ))}
        </div>
      )}

      {!isYearHdr && !opened && hasRevealableNotes && (
        <div className="no-print" dir={dir} style={{ marginTop: "0.45rem" }}>
          <button
            type="button"
            className="subtle-btn"
            dir={dir}
            style={
              studyMode === "kinyan"
                ? undefined
                : { fontSize: "0.72rem", padding: "0.2rem 0.55rem" }
            }
            data-reveal={`seg-${String(sIdx)}`}
            onClick={() => { onRevealSeg(sIdx); }}
          >
            {studyMode === "kinyan" ? dict.revealSegBiur : dict.openSegBiur}
          </button>
        </div>
      )}

      {!isYearHdr && tier2Pars.length > 0 && (
        <div className="ayen-od-strip no-print" dir={dir}>
          <span className="ayen-od-label" dir={dir}>
            {dict.ayenOdLabel}
          </span>
          <div className="ayen-od-pills">
            {tier2Pars.map((p) => {
              const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
              const streamKey =
                p.target_work.intellectual_stream ?? "kabbalah_rishonim";
              const slbl = streamLabelUi(uiLang, p.target_work);
              const tip =
                p.one_line_note_he !== undefined && p.one_line_note_he !== ""
                  ? `${slbl}: ${p.one_line_note_he}`
                  : slbl;
              return (
                <a
                  key={p.parallel_id}
                  className={`ayen-od-pill stream-${streamKey}`}
                  href={buildParallelHref(p)}
                  data-par-id={p.parallel_id}
                  title={tip}
                  dir={dir}
                >
                  <span
                    className={`ayen-od-dot stream-${streamKey}`}
                    aria-hidden="true"
                  />
                  <bdi dir="rtl">{pRefUi}</bdi>
                </a>
              );
            })}
          </div>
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
