import { memo, useEffect, useRef, useState, type ReactNode } from "react";
import type { Highlight, SegmentNote } from "../../../study-store.ts";
import { getDisplaySegmentText } from "../../../hebrew-text.ts";
import { formatRefUi } from "../../../ui-helpers.ts";
import {
  ROLE_LABELS,
  getUiDir,
  getUiStrings,
  streamLabelUi,
} from "../../i18n/strings.ts";
import {
  measureSegmentMarginRailBars,
  scrollBlueprintMoveIntoView,
  type BlueprintMoveSpec,
  type MarginZoneRailBar,
} from "../../reader/blueprintDomMapper.ts";
import {
  setActiveBlueprintStep,
  setHoveredBlueprintStep,
  useBlueprintUiState,
} from "../../reader/blueprintStore.ts";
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
import {
  biurNoteKindLabelUi,
  resolveParallelStance,
  stanceLabelUi,
  summarizeSegmentStanceCounts,
} from "../../lib/printParityTaxonomy.ts";
import { intToGematria, safeHttpUrl, toSefariaUrl } from "../../utils/format.ts";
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

const EMPTY_BLUEPRINT_MOVES: readonly BlueprintMoveSpec[] = [];
const EMPTY_RAIL_BARS: readonly MarginZoneRailBar[] = [];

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
  readonly blueprintMoves?: readonly BlueprintMoveSpec[];
  readonly showBlueprintRail?: boolean;
  readonly kinyanRevealed?: ReadonlySet<string>;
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
  blueprintMoves,
  showBlueprintRail,
  kinyanRevealed,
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

  const segBlockRef = useRef<HTMLDivElement | null>(null);
  const bpUi = useBlueprintUiState();
  const [measuredRailBars, setMeasuredRailBars] =
    useState<readonly MarginZoneRailBar[]>(EMPTY_RAIL_BARS);
  const activeMoves = blueprintMoves ?? EMPTY_BLUEPRINT_MOVES;
  const railEnabled =
    !isYearHdr &&
    showBlueprintRail === true &&
    activeMoves.length > 0;
  const railBars = railEnabled ? measuredRailBars : EMPTY_RAIL_BARS;

  useEffect(() => {
    const el = segBlockRef.current;
    if (!railEnabled || el === null) {
      return;
    }
    const revSet = kinyanRevealed ?? new Set<string>();
    const recompute = (): void => {
      setMeasuredRailBars(
        measureSegmentMarginRailBars(
          el,
          activeMoves,
          studyMode === "kinyan",
          revSet,
        ),
      );
    };
    let rafId = requestAnimationFrame(recompute);
    const obs = new ResizeObserver(() => {
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(recompute);
    });
    obs.observe(el);
    return () => {
      cancelAnimationFrame(rafId);
      obs.disconnect();
    };
  }, [railEnabled, activeMoves, studyMode, kinyanRevealed, showNikud, showPunct]);

  const segBlockActive = isActiveSeg && activeSubSegIndex === null;
  const hasSharedLayer = (sharedAnnotations?.length ?? 0) > 0;
  const sefariaSegUrl = toSefariaUrl(segment.sefaria_segment_ref);
  const stanceHairline =
    !isYearHdr && readingLens >= 3
      ? summarizeSegmentStanceCounts(tier2Pars, selfRefs, uiLang)
      : [];
  const biurNotes = !isYearHdr && readingLens >= 1 && opened ? (segment.biur_notes ?? []) : [];

  return (
    <div
      ref={segBlockRef}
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
      {railEnabled && railBars.length > 0 && (
        <div
          className="bp-margin-zone-rail no-print"
          data-bp-margin-rail="1"
          aria-hidden="false"
        >
          {railBars.map((bar) => {
            const isBarActive =
              bpUi.activeStepId === bar.stepId ||
              bpUi.hoveredStepId === bar.stepId;
            return (
              <button
                key={bar.stepId}
                type="button"
                className={`bp-margin-zone-bar stage-${bar.stage}${isBarActive ? " is-active" : ""}${bar.isVeiled ? " is-veiled" : ""}`}
                style={{
                  top: `${String(bar.topPx)}px`,
                  height: `${String(bar.heightPx)}px`,
                }}
                data-bp-rail-step={bar.stepId}
                title={bar.isVeiled ? dict.blueprintVeiledLabel : `${bar.subLabelHe}: ${bar.summaryHe}`}
                onMouseEnter={() => {
                  setHoveredBlueprintStep(bar.stepId);
                }}
                onMouseLeave={() => {
                  setHoveredBlueprintStep(null);
                }}
                onClick={() => {
                  if (bar.isVeiled) {
                    onRevealSeg(sIdx);
                    return;
                  }
                  setActiveBlueprintStep(bar.stepId);
                  if (typeof window !== "undefined") {
                    const nextUrl = `${window.location.pathname}${window.location.search}#${bar.stepId}`;
                    window.history.replaceState(window.history.state, "", nextUrl);
                  }
                  const mv = activeMoves.find((m) => m.step_id === bar.stepId);
                  if (mv !== undefined && typeof document !== "undefined") {
                    scrollBlueprintMoveIntoView(document, mv);
                  }
                }}
              >
                <span className="bp-margin-zone-lbl">{bar.subLabelHe}</span>
              </button>
            );
          })}
        </div>
      )}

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
              onClick={() => { onCopySeg(getDisplaySegmentText(segment, showNikud), sIdx); }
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

          {sefariaSegUrl !== "" && (
            <a
              className="ext-link no-print"
              dir={dir}
              style={{ fontSize: "var(--fs-micro)" }}
              href={sefariaSegUrl}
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

      {!isYearHdr &&
        readingLens >= 3 &&
        citations.some(
          (c) => c.apparatus_tier === "remez" || c.citation_mode === "implicit_allusion",
        ) && (
          <div
            className="ayen-od-strip remez-apparatus-strip no-print"
            data-remez-drawer="1"
            dir={dir}
          >
            <span className="ayen-od-label" dir={dir}>
              {dict.remezDrawerLabel}
            </span>
            <div className="ayen-od-links">
              {citations
                .filter(
                  (c) =>
                    c.apparatus_tier === "remez" ||
                    c.citation_mode === "implicit_allusion",
                )
                .map((c, idx) => {
                  const refUi = formatRefUi(c.sefaria_ref, c.display_ref_he);
                  return (
                    <span key={c.citation_id} className="ayen-od-entry">
                      {idx > 0 && (
                        <span className="ayen-od-sep" aria-hidden="true">
                          {" · "}
                        </span>
                      )}
                      <a
                        className="ayen-od-link"
                        href={buildCitHref(c, 0)}
                        data-remez-cit-id={c.citation_id}
                        title={c.biur_note_he ?? refUi}
                        dir={dir}
                      >
                        <bdi dir="rtl">
                          [{String(c._num)}] {refUi}
                        </bdi>
                      </a>
                    </span>
                  );
                })}
            </div>
          </div>
        )}

      {biurNotes.length > 0 && (
        <div className="seg-biur-notes-strip no-print" data-seg-biur-notes="1" dir="rtl">
          {biurNotes.map((bn) => (
            <span key={bn.note_id} className={`seg-biur-note-pill kind-${bn.kind}`}>
              <strong className="biur-note-kind-tag">
                {biurNoteKindLabelUi(uiLang, bn.kind)} · {bn.anchor_he}:
              </strong>{" "}
              <span>{bn.explanation_he}</span>
              {bn.root_display_he !== undefined && bn.root_display_he !== "" && (
                <span className="biur-note-root-ref"> ({bn.root_display_he})</span>
              )}
            </span>
          ))}
        </div>
      )}

      {!isYearHdr && readingLens >= 3 && stanceHairline.length > 0 && (
        <div className="stance-hairline-row no-print" data-stance-hairline="1" dir={dir}>
          {stanceHairline.map((bucket) => (
            <span
              key={bucket.tone}
              className={`stance-hairline-chip tone-${bucket.tone}`}
            >
              {String(bucket.count)} {bucket.label}
            </span>
          ))}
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
              const stanceShort = stanceLabelUi(uiLang, resolveParallelStance(p), true);
              const tip =
                p.one_line_note_he !== undefined && p.one_line_note_he !== ""
                  ? `${stanceShort} · ${slbl}: ${p.one_line_note_he}`
                  : `${stanceShort} · ${slbl}`;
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
