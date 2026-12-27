import { useQuery } from "@tanstack/react-query";
import {
  memo,
  useCallback,
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FocusEvent,
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import { getMistakes } from "../../../mistake-store.ts";
import { serializeRevealedSet } from "../../../router.ts";
import {
  addStudyTableItem,
  getAllHighlights,
  getAllNotes,
  getBookmarks,
  getStudyTableItems,
  removeStudyTableItem,
  type Highlight,
  type SegmentNote,
} from "../../../study-store.ts";
import { getNumberedCitations } from "../../../ui-helpers.ts";
import {
  blueprintMatchesQueryOptions,
  crossYearMatrixQueryOptions,
  graphDetailsQueryOptions,
  graphTopologyQueryOptions,
  hasDataModule,
  sugyaDossiersQueryOptions,
} from "../../data/queries.ts";
import {
  biurNoteKindLabelUi,
  formatArcSignatureUi,
  formatBiographicalBracket,
  resolveParallelStance,
  scopeLabelUi,
  stanceLabelUi,
  stratumLabelUi,
} from "../../lib/printParityTaxonomy.ts";
import {
  REL_LABELS,
  authorNameUi,
  courtLabelUi,
  eraLabelUi,
  formatHebrewYearDisplay,
  formatOccasionUi,
  formatRefUi,
  getUiDir,
  getUiStrings,
  providerLabelUi,
  sectionTitleUi,
  seferTitleUi,
  streamLabelUi,
} from "../../i18n/strings.ts";
import {
  clearBlueprintCssHighlights,
  scrollBlueprintMoveIntoView,
  syncBlueprintCssHighlights,
  type BlueprintMoveSpec,
} from "../../reader/blueprintDomMapper.ts";
import {
  parseBlueprintDeepLinkHash,
  resetBlueprintUiState,
  setActiveBlueprintStep,
  useBlueprintUiState,
} from "../../reader/blueprintStore.ts";
import type { NumberedCitation } from "../../reader/makorSegments.ts";
import {
  buildBacklinksForMaamar,
  buildCompassQuadrants,
  buildCrossYearSiblingsForMaamar,
  buildMaamarCorrespondenceCards,
  collectMaamarBlueprintMoves,
  buildQrSvgPathData,
  computeNoteToNotePointers,
  extractClickedHebrewWord,
  findDiscoursePivotRanges,
  generateWordLookupCandidates,
  isLiturgyCitation,
  queryLiveSefariaWords,
} from "../../reader/engineAdapters.ts";
import {
  getAnchorRect,
  getLastLineAnchorRect,
  hidePreviewPopover,
  hideRtPopover,
  isRtPopoverPinned,
  pulseGlossGroup,
  setSlipAnchorEl,
  setSlipOverlapCitIds,
  showInlinePopover,
  showPreviewPopover,
  triggerSlipPulseIfOpen,
} from "../../reader/popoverStore.ts";
import {
  bumpStudyRevision,
  getAppBridgeActions,
  getAppBridgeSnapshot,
  useAppSelector,
  type AppBridgeActions,
} from "../../state/appBridge.ts";
import type {
  BlueprintMatchPair,
  Citation,
  CompositeSugyaThread,
  LineageTriadItem,
  Maamar,
  Parallel,
  RhetoricalStance,
  SelfRef,
  SugyaDossierEntry,
  ThemeItem,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import {
  cssEscapeId,
  intToGematria,
  isSourceTextUnavailable,
  normalizeExternalUrl,
  truncateAtWordBoundary,
} from "../../utils/format.ts";
import { ChainChips } from "../common/ChainChips.tsx";
import {
  CloseIcon,
  DisputationIcon,
  LiturgyIcon,
  ReturnTrailIcon,
  RiverIcon,
  VerificationSeal,
} from "../common/Icons.tsx";
import { getCitationSealStatus } from "../../utils/sealStatus.ts";
import { handleSourceChipClick } from "../common/chipPopupHandlers.ts";
import { LabeledHebrewCard } from "../common/LabeledHebrewCard.tsx";
import { MasterNameButton } from "../common/MasterNameButton.tsx";
import { SourceLicenseBar } from "../common/SourceLicenseBar.tsx";
import { BacklinksFooter } from "./BacklinksFooter.tsx";
import { CitationSlip } from "./CitationSlip.tsx";
import { CompassEgoGraph } from "./CompassEgoGraph.tsx";
import {
  CorrespondenceCard,
  type CorrespondenceGroupView,
} from "./CorrespondenceCard.tsx";
import { DisputationCompareView } from "./DisputationCompareView.tsx";
import { EraContextPopover } from "./EraContextPopover.tsx";
import { GraphTrailBar } from "./GraphTrailBar.tsx";
import { InlinePopover } from "./InlinePopover.tsx";
import { MiniOutline } from "./MiniOutline.tsx";
import { SegmentCard } from "./SegmentCard.tsx";
import { SelectionToolbar } from "./SelectionToolbar.tsx";
import { SlidingPaneStack } from "./SlidingPaneStack.tsx";
import { StudyControlsBar } from "./StudyControlsBar.tsx";
import { WordLookupPopover } from "./WordLookupPopover.tsx";

const EMPTY_HIGHLIGHTS: readonly Highlight[] = [];

const qrPathCache = new Map<string, ReturnType<typeof buildQrSvgPathData>>();

function getQrPathForUrl(url: string): ReturnType<typeof buildQrSvgPathData> {
  const hit = qrPathCache.get(url);
  if (hit !== undefined) return hit;
  const computed = buildQrSvgPathData(url);
  if (qrPathCache.size > 64) qrPathCache.clear();
  qrPathCache.set(url, computed);
  return computed;
}

function findSubSegForCitation(
  maamar: Maamar,
  cit: Citation,
  showPunct: boolean,
): number | null {
  if (!showPunct) return null;
  const seg = maamar.segments.find((s) => s.seg_index === cit.seg_index);
  if (
    seg === undefined ||
    (seg.discourse_role === "year_header" && seg.source_raw.length < 40)
  ) {
    return null;
  }
  const subs = seg.editorial?.sub_segments;
  if (subs === undefined || subs.length < 2) return null;
  const pos = cit.source_anchor?.char_start ?? 0;
  const match = subs.find((sub) => pos >= sub.raw_start && pos <= sub.raw_end);
  return match?.sub_index ?? subs[0]?.sub_index ?? null;
}

interface MavoSectionProps {
  readonly maamar: Maamar;
  readonly uiLang: UiLang;
  readonly isKinyan: boolean;
  readonly mavoVeiled: boolean;
  readonly highlightedKushyaId: string | null;
  readonly currentSegIndex: number | null;
  readonly currentSubSegIndex: number | null;
  readonly revealedKey: string;
  readonly actions: Partial<AppBridgeActions>;
}

const MavoSection = memo(function MavoSection({
  maamar,
  uiLang,
  isKinyan,
  mavoVeiled,
  highlightedKushyaId,
  currentSegIndex,
  currentSubSegIndex,
  revealedKey,
  actions,
}: MavoSectionProps): ReactNode {
  const mavo = maamar.mavo;
  if (mavo === undefined) return null;

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const kushyos = mavo.kushyos ?? [];
  const openingAnchor = mavo.opening_anchor;
  const openingRefUi =
    openingAnchor !== undefined
      ? formatRefUi(openingAnchor.sefaria_ref, openingAnchor.display_ref_he)
      : "";
  const openingUrl = normalizeExternalUrl(openingAnchor?.sefaria_url);
  const bridge = mavo.core_yesod?.halacha_to_chassidus_bridge ?? null;

  return (
    <section className="mavo-box" aria-label={dict.mavoTitle}>
      <div className="mavo-box-header" dir={dir}>
        <span className="mavo-box-title" dir={dir}>
          {dict.mavoTitle}
        </span>
        {openingUrl !== "" && (
          <a
            className="mavo-anchor-btn ext-link"
            dir={dir}
            href={openingUrl}
            target="_blank"
            rel="noopener noreferrer"
          >
            {dict.mavoOpeningAnchor(openingRefUi)}
          </a>
        )}
      </div>

      {isKinyan && mavoVeiled ? (
        <div className="kinyan-veil-box" dir={dir}>
          <div
            dir={dir}
            style={{ marginBottom: "0.5rem", fontFamily: "var(--font-biur)" }}
          >
            <strong>{dict.kinyanVeilLead}</strong> {dict.kinyanVeilBody}
          </div>
          <button
            type="button"
            className="kinyan-reveal-btn"
            dir={dir}
            data-reveal="mavo"
            onClick={() => actions.revealKinyanKey?.("mavo")}
          >
            {dict.kinyanRevealMavo}
          </button>
        </div>
      ) : (
        <>
          <p className="mavo-summary-text" dir="rtl">
            {mavo.summary_he}
          </p>
          <div className="mahalach-grid">
            {kushyos.length > 0 && (
              <div className="kushya-rail">
                {kushyos.map((k, kIdx) => {
                  const badgeLbl =
                    uiLang === "en"
                      ? `Question ${String(kIdx + 1)}`
                      : k.label_he;
                  const jumpLbl = dict.kushyaJumpHint(
                    intToGematria(k.raised_in_seg),
                    k.resolved_in_segs.map(intToGematria).join(", "),
                    k.raised_in_seg,
                    k.resolved_in_segs.join(", "),
                  );
                  const isActiveKushya = k.kushya_id === highlightedKushyaId;
                  const targetSeg = k.resolved_in_segs[0] ?? k.raised_in_seg;
                  const kushyaHref =
                    actions.buildReaderRouteUrl?.({
                      maamarId: maamar.maamar_id,
                      seg: isActiveKushya ? currentSegIndex : targetSeg,
                      sub: isActiveKushya ? currentSubSegIndex : null,
                      kushya: isActiveKushya ? null : k.kushya_id,
                      revealed: revealedKey,
                    }) ?? "#";
                  return (
                    <a
                      key={k.kushya_id}
                      className={`kushya-card${isActiveKushya ? " active" : ""}`}
                      href={kushyaHref}
                      data-kid={k.kushya_id}
                      aria-current={isActiveKushya ? "true" : undefined}
                      title={dict.kushyaCardTitle}
                    >
                      <span className="kushya-badge" dir={dir}>
                        {badgeLbl}
                      </span>
                      <span className="kushya-text" dir="rtl">
                        {k.question_he}
                      </span>
                      <span className="kushya-jump-hint" dir={dir}>
                        {jumpLbl}
                      </span>
                    </a>
                  );
                })}
              </div>
            )}

            {mavo.core_yesod !== undefined && (
              <LabeledHebrewCard
                cardClass="yesod-card"
                labelText={dict.coreYesodLabel}
                uiLang={uiLang}
              >
                {mavo.core_yesod.statement_he}
              </LabeledHebrewCard>
            )}

            {bridge !== null && (
              <LabeledHebrewCard
                cardClass="bridge-card"
                labelText={dict.halachaBridgeLabel}
                uiLang={uiLang}
              >
                <strong>
                  {bridge.halachic_topic_he ?? ""} (
                  {bridge.source_ref_he ?? ""}):
                </strong>{" "}
                {bridge.conceptual_translation_he ?? ""}
              </LabeledHebrewCard>
            )}

            {mavo.avodah_takeaway_he !== undefined &&
              mavo.avodah_takeaway_he !== "" && (
                <LabeledHebrewCard
                  cardClass="avodah-card"
                  labelText={dict.avodahTakeawayLabel}
                  uiLang={uiLang}
                >
                  {mavo.avodah_takeaway_he}
                </LabeledHebrewCard>
              )}
          </div>
        </>
      )}
    </section>
  );
});

interface BiurimEntryItem {
  readonly key: string;
  readonly segIndex: number;
  readonly glossId?: string;
  readonly kindBadge?: string;
  readonly rootRefHe?: string;
  readonly headHe: string;
  readonly bodyHe: string;
}

interface BiurimSectionProps {
  readonly maamar: Maamar;
  readonly uiLang: UiLang;
}

const BiurimSection = memo(function BiurimSection({
  maamar,
  uiLang,
}: BiurimSectionProps): ReactNode {
  const items = useMemo<readonly BiurimEntryItem[]>(() => {
    const list: BiurimEntryItem[] = [];
    for (const seg of maamar.segments) {
      if (seg.discourse_role === "year_header" && seg.source_raw.length < 40) {
        continue;
      }
      for (let gIdx = 0; gIdx < (seg.glosses_he ?? []).length; gIdx += 1) {
        const g = seg.glosses_he?.[gIdx];
        if (g === undefined || g.phrase_he.trim() === "" || g.gloss_he.trim() === "") {
          continue;
        }
        list.push({
          key: `gl-${String(seg.seg_index)}-${String(gIdx)}`,
          segIndex: seg.seg_index,
          glossId: `s${String(seg.seg_index)}-g${String(gIdx)}`,
          headHe: g.phrase_he.trim(),
          bodyHe: g.gloss_he.trim(),
        });
      }
      for (const bn of seg.biur_notes ?? []) {
        list.push({
          key: `bn-${bn.note_id}`,
          segIndex: seg.seg_index,
          kindBadge: biurNoteKindLabelUi(uiLang, bn.kind),
          ...(bn.root_display_he !== undefined && bn.root_display_he !== ""
            ? { rootRefHe: bn.root_display_he }
            : {}),
          headHe: bn.anchor_he,
          bodyHe: bn.explanation_he,
        });
      }
    }
    return list;
  }, [maamar, uiLang]);

  if (items.length === 0) return null;
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  return (
    <section
      className="biurim-section"
      aria-label={dict.biurimBandHeading}
      data-apparatus-band="biurim"
    >
      <div className="sefer-divider-heading" dir={dir}>
        {dict.biurimBandHeading}
      </div>
      <div className="biurim-two-col">
        {items.map((item) => {
          const segLbl =
            uiLang === "en"
              ? `Seg. ${String(item.segIndex)}`
              : `אות ${intToGematria(item.segIndex)}`;
          return (
            <div
              key={item.key}
              className="biur-item biur-band-item seg-gloss-chip"
              data-gloss-id={item.glossId}
              tabIndex={0}
              role="button"
              dir="rtl"
            >
              <span className="biur-item-head">
                {segLbl}
                {item.kindBadge !== undefined ? ` · [${item.kindBadge}]` : ""} · {item.headHe}:
              </span>{" "}
              <span>{item.bodyHe}</span>
              {item.rootRefHe !== undefined && (
                <span className="biur-note-root-ref"> ({item.rootRefHe})</span>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
});

interface HearotSectionProps {
  readonly numberedCits: readonly NumberedCitation[];
  readonly notePointers: Readonly<Record<string, number>>;
  readonly uiLang: UiLang;
  readonly buildCitHref: (c: NumberedCitation, anchorIdx?: number) => string;
}

const HearotSection = memo(function HearotSection({
  numberedCits,
  notePointers,
  uiLang,
  buildCitHref,
}: HearotSectionProps): ReactNode {
  if (numberedCits.length === 0) return null;
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  return (
    <section
      className="hearot-section"
      aria-label={dict.hearotHeading}
      data-apparatus-band="tziyunim"
    >
      <div className="sefer-divider-heading" dir={dir}>
        {dict.tziyunimBandHeading}
      </div>
      <div className="hearot-two-col">
        {numberedCits.map((c) => {
          const isUnconf = isSourceTextUnavailable(c);
          const refUi = formatRefUi(c.sefaria_ref, c.display_ref_he);
          const prov = c.source_provider ?? "sefaria";
          const snipText = (
            isUnconf ? c.source_anchor?.exact_text : c.canonical_excerpt_he
          )?.trim() ?? "";
          const earlierNum = notePointers[c.citation_id];

          return (
            <a
              key={c.citation_id}
              className="heara-item"
              href={buildCitHref(c, 0)}
              data-cit-id={c.citation_id}
            >
              <div
                dir={dir}
                style={{
                  display: "flex",
                  alignItems: "baseline",
                  gap: "0.35rem",
                  flexWrap: "wrap",
                }}
              >
                <span className="heara-num" dir="ltr">
                  {c._num}.
                </span>
                <span className="heara-ref" dir="rtl">
                  {refUi}
                </span>
                {earlierNum !== undefined && (
                  <span className="note-to-note-chip" dir={dir}>
                    ({dict.seeEarlierNoteLink(earlierNum)})
                  </span>
                )}
                {isLiturgyCitation(c) && (
                  <span className="category-badge-liturgy" dir={dir}>
                    <LiturgyIcon size={11} />
                    {uiLang === "en" ? dict.liturgyCategoryEn : dict.liturgyCategoryHe}
                  </span>
                )}
                {c.citation_mode === "implicit_allusion" && (
                  <span
                    className="implicit-allusion-badge"
                    data-implicit-allusion-badge="1"
                    dir={dir}
                  >
                    {dict.implicitAllusionBadge}
                  </span>
                )}
                {isUnconf ? (
                  <span
                    className="badge-unconfirmed"
                    dir={dir}
                    title={dict.badgeUnconfirmedTitle}
                    style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}
                  >
                    <VerificationSeal status="unavailable" size={13} />
                    {dict.badgeUnconfirmed}
                  </span>
                ) : (
                  <>
                    <span
                      className="badge-verified"
                      dir="ltr"
                      title={dict.badgeVerifiedTitle}
                    >
                      <VerificationSeal status={getCitationSealStatus(c)} size={13} />
                    </span>
                    {prov !== "sefaria" && (
                      <span className="heara-provider-tag" dir={dir}>
                        {providerLabelUi(uiLang, prov)}
                      </span>
                    )}
                  </>
                )}
              </div>

              {isUnconf ? (
                <>
                  <div className="heara-unavail-hint" dir={dir}>
                    {dict.hearaUnavailableHint}
                  </div>
                  {snipText !== "" && (
                    <div
                      dir="rtl"
                      style={{
                        fontFamily: "var(--font-makor)",
                        color: "var(--ink-muted)",
                        fontSize: "0.84rem",
                        marginTop: "0.15rem",
                      }}
                    >
                      ”{snipText.slice(0, 115)}
                      {snipText.length > 115 ? "..." : ""}“
                    </div>
                  )}
                </>
              ) : (
                <div
                  dir="rtl"
                  style={{
                    fontFamily: "var(--font-makor)",
                    color: "var(--ink-muted)",
                    fontSize: "0.86rem",
                    marginTop: "0.15rem",
                  }}
                >
                  ”{snipText.slice(0, 115)}
                  {snipText.length > 115 ? "..." : ""}“
                </div>
              )}

              {c.ellipsis_tail_he !== undefined && c.ellipsis_tail_he !== "" && (
                <div className="heara-ellipsis-tail" data-heara-ellipsis-tail="1" dir={dir}>
                  <bdi dir={dir}>
                    <strong>{uiLang === "en" ? "Full tail:" : "המשך הלשון:"}</strong>
                  </bdi>{" "}
                  <span dir="rtl">…{c.ellipsis_tail_he}</span>
                </div>
              )}

              {c.attribution_note_he !== undefined &&
                c.attribution_note_he !== "" && (
                  <div
                    style={{
                      color: "var(--brand-navy)",
                      fontSize: "0.8rem",
                      marginTop: "0.25rem",
                    }}
                  >
                    <span dir={dir} style={{ fontWeight: 700 }}>
                      {dict.identifiedSourcePrefix}
                    </span>{" "}
                    <bdi dir="rtl">{c.attribution_note_he}</bdi>
                  </div>
                )}

              {c.diyuk_check?.has_verbal_diyuk === true && (
                <div
                  dir={dir}
                  style={{
                    marginTop: "0.25rem",
                    display: "flex",
                    gap: "0.35rem",
                    flexWrap: "wrap",
                    alignItems: "center",
                  }}
                >
                  <span
                    className={`diyuk-badge${c.diyuk_check.diyuk_phrase_in_sefaria === true ? " is-verified" : ""}`}
                    dir="rtl"
                  >
                    <VerificationSeal
                      status={c.diyuk_check.diyuk_phrase_in_sefaria === true ? "deterministic" : "unconfirmed"}
                      size={12}
                    />
                    {dict.verbalDiyukBadge(
                      c.diyuk_check.diyuk_phrase_he ?? "",
                    )}
                  </span>
                </div>
              )}

              {((c.cited_via?.length ?? 0) > 0 ||
                (c.chain_children?.length ?? 0) > 0) && (
                <ChainChips
                  citation={c}
                  uiLang={uiLang}
                  interactive={false}
                />
              )}

              {c.diyuk_check?.girsa_variant_note_he !== undefined &&
                c.diyuk_check.girsa_variant_note_he !== "" && (
                  <div
                    style={{
                      color: "var(--brand-gold)",
                      fontSize: "0.8rem",
                      marginTop: "0.25rem",
                    }}
                  >
                    <span dir={dir} style={{ fontWeight: 700 }}>
                      {dict.girsaNotePrefix}
                    </span>{" "}
                    <bdi dir="rtl">
                      {c.diyuk_check.girsa_variant_note_he}
                    </bdi>
                  </div>
                )}
            </a>
          );
        })}
      </div>
    </section>
  );
});

interface SugyaDossiersAndBlueprintSectionProps {
  readonly maamar: Maamar;
  readonly compositeThreads: readonly CompositeSugyaThread[];
  readonly dossiersById: Readonly<Record<string, SugyaDossierEntry>>;
  readonly blueprintMatches: readonly BlueprintMatchPair[];
  readonly uiLang: UiLang;
  readonly actions: Partial<AppBridgeActions>;
}

const SugyaDossiersAndBlueprintSection = memo(function SugyaDossiersAndBlueprintSection({
  maamar,
  compositeThreads,
  dossiersById,
  blueprintMatches,
  uiLang,
  actions,
}: SugyaDossiersAndBlueprintSectionProps): ReactNode {
  if (compositeThreads.length === 0 && blueprintMatches.length === 0) {
    return null;
  }
  const dir = getUiDir(uiLang);
  const regionLabel =
    uiLang === "en"
      ? "Multi-Stratum Sugya Essays & Discourse Counterparts"
      : "עיונים משולבים בסוגיא ומקבילות מבניות";

  return (
    <section className="sugya-dossiers-box" aria-label={regionLabel}>
      {compositeThreads.length > 0 && (
        <div className="composite-threads-grid" data-composite-threads="1" dir="rtl">
          <div className="composite-threads-heading" dir={dir}>
            {uiLang === "en"
              ? "Multi-Stratum Sugya Essays (Chazal → Rishonim → Beit Midrash)"
              : "עיונים משולבים בסוגיא (מן המקור בחז״ל והמפרשים עד בית המדרש החסידי)"}
          </div>
          {compositeThreads.map((thr) => {
            const linkedDossier =
              thr.sugya_dossier_id !== undefined
                ? dossiersById[thr.sugya_dossier_id]
                : undefined;
            const primaryMid = linkedDossier?.primary_maamar_id;
            const primaryHref =
              primaryMid !== undefined && primaryMid !== maamar.maamar_id
                ? actions.buildMaamarUrl?.(primaryMid, {
                    seg: linkedDossier?.primary_seg_index ?? 1,
                  }) ?? `/maamar/${primaryMid}`
                : "";
            return (
              <div key={thr.thread_id} className="composite-thread-card" dir="rtl">
                <div className="composite-thread-head">
                  <strong>
                    אות {intToGematria(thr.seg_index)} · ד״ה {thr.dibur_hamatchil_he}
                  </strong>
                  <span className="composite-thread-sub">{thr.title_he}</span>
                </div>
                {thr.see_dossier_ref_he !== undefined && thr.see_dossier_ref_he !== "" && (
                  <div className="dossier-crossref-banner" data-dossier-pointer="1">
                    {primaryHref !== "" ? (
                      <a href={primaryHref} className="dossier-pointer-link" dir="rtl">
                        {thr.see_dossier_ref_he} ←
                      </a>
                    ) : (
                      <span dir="rtl">{thr.see_dossier_ref_he}</span>
                    )}
                  </div>
                )}
                <ol className="composite-thread-steps">
                  {thr.steps.map((step, sIdx) => (
                    <li
                      key={`${thr.thread_id}-${String(sIdx)}`}
                      className={
                        step.is_biographical_bracket === true
                          ? "composite-step is-biographical"
                          : "composite-step"
                      }
                    >
                      <span className="composite-step-stratum">
                        {stratumLabelUi(uiLang, step.stratum)}
                      </span>
                      {" · "}
                      <strong>{step.display_ref_he}:</strong>{" "}
                      <span>
                        {formatBiographicalBracket(
                          step.note_he,
                          step.is_biographical_bracket === true,
                        )}
                      </span>
                    </li>
                  ))}
                </ol>
              </div>
            );
          })}
        </div>
      )}

      {blueprintMatches.length > 0 && (
        <div className="blueprint-matches-strip no-print" data-blueprint-matches="1" dir={dir}>
          <div className="composite-threads-heading" dir={dir}>
            {uiLang === "en"
              ? "Whole-Discourse Structural Counterparts"
              : "מקבילות מבניות לכלל מהלך המאמר"}
          </div>
          <div className="blueprint-matches-cards">
            {blueprintMatches.slice(0, 3).map((bm) => {
              const targetHref =
                bm.target_maamar_id !== undefined && bm.target_maamar_id !== ""
                  ? actions.buildMaamarUrl?.(bm.target_maamar_id) ??
                    `/maamar/${bm.target_maamar_id}`
                  : "";
              return (
                <div key={bm.match_id} className="blueprint-match-card" dir="rtl">
                  <div className="blueprint-match-top">
                    <strong dir="rtl">{bm.target_display_he}</strong>
                    <span className="blueprint-arc-badge" dir={dir}>
                      {formatArcSignatureUi(bm.arc_signature, uiLang)}
                    </span>
                  </div>
                  <div className="blueprint-match-summary" dir="rtl">{bm.summary_he}</div>
                  {targetHref !== "" && (
                    <a href={targetHref} className="dossier-pointer-link" dir={dir}>
                      {uiLang === "en" ? "Open Counterpart Discourse →" : "פתח מאמר מקביל ←"}
                    </a>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
});

interface IyunimSectionProps {
  readonly maamar: Maamar;
  readonly tier1Pars: readonly Parallel[];
  readonly triad: LineageTriadItem | undefined;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
  readonly actions: Partial<AppBridgeActions>;
}

const IyunimSection = memo(function IyunimSection({
  maamar,
  tier1Pars,
  triad,
  tocById,
  uiLang,
  actions,
}: IyunimSectionProps): ReactNode {
  const iyunStreamFilter = useAppSelector((s) => s.iyunStreamFilter);
  const iyunCourtFilter = useAppSelector((s) => s.iyunCourtFilter);
  const [stanceFilter, setStanceFilter] = useState<"all" | RhetoricalStance>("all");
  const [openDisputationIds, setOpenDisputationIds] = useState<ReadonlySet<string>>(
    () => new Set(),
  );

  if (tier1Pars.length === 0) {
    return null;
  }

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const relMap = REL_LABELS[uiLang];
  const triadArrow = uiLang === "en" ? "→" : "←";

  const tier1Streams: [string, string][] = [];
  const seenStreams = new Set<string>();
  const tier1Courts: [string, string][] = [];
  const seenCourts = new Set<string>();
  for (const p of tier1Pars) {
    const sk = p.target_work.intellectual_stream;
    if (sk !== undefined && sk !== "" && !seenStreams.has(sk)) {
      seenStreams.add(sk);
      tier1Streams.push([sk, streamLabelUi(uiLang, p.target_work)]);
    }
    const ck = p.target_work.court_id;
    if (ck !== undefined && ck !== "" && !seenCourts.has(ck)) {
      seenCourts.add(ck);
      tier1Courts.push([ck, courtLabelUi(uiLang, ck)]);
    }
  }
  const activeStreamFilter =
    iyunStreamFilter === "all" || seenStreams.has(iyunStreamFilter)
      ? iyunStreamFilter
      : "all";
  const activeCourtFilter =
    iyunCourtFilter === "all" || seenCourts.has(iyunCourtFilter)
      ? iyunCourtFilter
      : "all";
  const tier1Stances: [RhetoricalStance, string][] = [];
  const seenStances = new Set<RhetoricalStance>();
  for (const p of tier1Pars) {
    const st = resolveParallelStance(p);
    if (!seenStances.has(st)) {
      seenStances.add(st);
      tier1Stances.push([st, stanceLabelUi(uiLang, st, true)]);
    }
  }
  const activeStanceFilter =
    stanceFilter === "all" || seenStances.has(stanceFilter) ? stanceFilter : "all";

  return (
    <section className="iyunim-box" aria-label={dict.iyunimHeading}>
      <div className="iyunim-box-header" dir={dir}>
        <span>{dict.iyunimHeading}</span>

        {tier1Streams.length >= 2 && (
          <div className="iyun-stream-filters no-print" dir={dir}>
            <button
              type="button"
              className={`iyun-filter-btn${activeStreamFilter === "all" ? " active" : ""}`}
              data-iyun-stream="all"
              aria-pressed={activeStreamFilter === "all"}
              dir={dir}
              onClick={() => actions.setIyunStreamFilter?.("all")}
            >
              {dict.iyunFilterAll} ({tier1Pars.length})
            </button>
            {tier1Streams.map(([sk, slbl]) => (
              <button
                key={sk}
                type="button"
                className={`iyun-filter-btn stream-${sk}${activeStreamFilter === sk ? " active" : ""}`}
                data-iyun-stream={sk}
                aria-pressed={activeStreamFilter === sk}
                dir={dir}
                onClick={() => actions.setIyunStreamFilter?.(sk)}
              >
                {slbl}
              </button>
            ))}
          </div>
        )}

        {tier1Courts.length >= 2 && (
          <div className="iyun-court-filters no-print" dir={dir}>
            <button
              type="button"
              className={`iyun-filter-btn iyun-court-btn${activeCourtFilter === "all" ? " active" : ""}`}
              data-iyun-court="all"
              aria-pressed={activeCourtFilter === "all"}
              dir={dir}
              onClick={() => actions.setIyunCourtFilter?.("all")}
            >
              {dict.iyunCourtAll}
            </button>
            {tier1Courts.map(([ck, clbl]) => (
              <button
                key={ck}
                type="button"
                className={`iyun-filter-btn iyun-court-btn${activeCourtFilter === ck ? " active" : ""}`}
                data-iyun-court={ck}
                aria-pressed={activeCourtFilter === ck}
                dir={dir}
                onClick={() => actions.setIyunCourtFilter?.(ck)}
              >
                {clbl}
              </button>
            ))}
          </div>
        )}

        {tier1Stances.length >= 2 && (
          <div className="iyun-stance-filters no-print" data-stance-filter-bar="1" dir={dir}>
            <button
              type="button"
              className={`iyun-filter-btn${activeStanceFilter === "all" ? " active" : ""}`}
              data-iyun-stance="all"
              aria-pressed={activeStanceFilter === "all"}
              onClick={() => { setStanceFilter("all"); }}
            >
              {uiLang === "en" ? "All Stances" : "כל הזיקות"}
            </button>
            {tier1Stances.map(([stKey, stLbl]) => (
              <button
                key={stKey}
                type="button"
                className={`iyun-filter-btn${activeStanceFilter === stKey ? " active" : ""}`}
                data-iyun-stance={stKey}
                aria-pressed={activeStanceFilter === stKey}
                onClick={() => { setStanceFilter(stKey); }}
              >
                {stLbl}
              </button>
            ))}
          </div>
        )}
      </div>

      {triad !== undefined && (
        <div className="triad-diagram" dir={dir}>
          <div className="triad-diagram-title" dir={dir}>
            {dict.lineageTriadHeading}
          </div>
          <div className="triad-flow" dir={dir}>
            <div className="triad-tier-box" dir={dir}>
              <div style={{ fontSize: "0.72rem", color: "var(--ink-muted)" }}>
                {dict.triadRootLabel}
              </div>
              <strong dir="rtl">
                {(triad.root_nodes ?? []).slice(0, 2).map((n, idx) => (
                  <span key={`${n.sefaria_ref ?? n.target_sefer_he ?? ""}-${String(idx)}`}>
                    {idx > 0 ? " · " : ""}
                    {n.sefaria_ref !== undefined && n.sefaria_ref !== "" ? (
                      <button
                        type="button"
                        className="inline-source-chip-btn"
                        aria-haspopup="dialog"
                        dir="rtl"
                        onClick={(e) => {
                          handleSourceChipClick(e, {
                            id: `reader-triad-rn:${triad.triad_id}:${n.sefaria_ref ?? String(idx)}`,
                            labelHe: n.display_ref_he ?? seferTitleUi(n.target_sefer_he ?? ""),
                            authorNameHe: n.author_he,
                            sefariaRef: n.sefaria_ref,
                            biurNoteHe: n.one_line_note_he,
                          });
                        }}
                      >
                        {seferTitleUi(n.target_sefer_he ?? "")}
                      </button>
                    ) : (
                      <MasterNameButton
                        text={seferTitleUi(n.target_sefer_he ?? "")}
                        matchText={n.author_he ?? n.target_sefer_he ?? ""}
                        uiLang={uiLang}
                        dir="rtl"
                      />
                    )}
                  </span>
                ))}
              </strong>
            </div>
            <span className="triad-arrow">{triadArrow}</span>
            <div
              className={`triad-tier-box${
                (triad.avnei_nezer_nodes?.length ?? 0) > 0 &&
                (triad.avnei_nezer_nodes ?? []).every(
                  (n) => n.source_text_available === false,
                )
                  ? " is-unavailable"
                  : ""
              }`}
              dir={dir}
            >
              <div style={{ fontSize: "0.72rem", color: "var(--ink-muted)" }}>
                <MasterNameButton
                  text={dict.triadAvneiNezerLabel}
                  matchText="אבני נזר"
                  uiLang={uiLang}
                  dir={dir}
                />
              </div>
              <strong dir="rtl">
                {(triad.avnei_nezer_nodes ?? []).slice(0, 2).map((n, idx) => {
                  const lbl = `${n.source_text_available === false ? "○ " : ""}${formatRefUi(n.sefaria_ref, n.display_ref_he)}`;
                  return (
                    <span key={`${n.sefaria_ref ?? lbl}-${String(idx)}`}>
                      {idx > 0 ? " · " : ""}
                      {n.sefaria_ref !== undefined && n.sefaria_ref !== "" ? (
                        <button
                          type="button"
                          className="inline-source-chip-btn"
                          aria-haspopup="dialog"
                          dir="rtl"
                          onClick={(e) => {
                            handleSourceChipClick(e, {
                              id: `reader-triad-an:${triad.triad_id}:${n.sefaria_ref ?? String(idx)}`,
                              labelHe: lbl,
                              authorNameHe: "אבני נזר",
                              sefariaRef: n.sefaria_ref,
                              biurNoteHe: n.one_line_note_he,
                            });
                          }}
                        >
                          {lbl}
                        </button>
                      ) : (
                        lbl
                      )}
                    </span>
                  );
                })}
              </strong>
            </div>
            <span className="triad-arrow">{triadArrow}</span>
            <div className="triad-tier-box is-target" dir={dir}>
              <div style={{ fontSize: "0.72rem", color: "var(--ink-muted)" }}>
                <MasterNameButton
                  text={dict.triadTargetLabel}
                  matchText="שם משמואל"
                  uiLang={uiLang}
                  dir={dir}
                />
              </div>
              <strong dir="rtl">{triad.title_he}</strong>
            </div>
          </div>
        </div>
      )}

      {tier1Pars.map((p) => {
        const streamKey =
          p.target_work.intellectual_stream ?? "kabbalah_rishonim";
        const streamLbl = streamLabelUi(uiLang, p.target_work);
        const courtId = p.target_work.court_id ?? "";
        const isOral = p.target_work.reliability === "oral_tradition";
        const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
        const authorUi = authorNameUi(
          uiLang,
          p.target_work.author_he ?? "",
        );
        const seferUi = seferTitleUi(p.target_work.sefer_he);
        const extHref = normalizeExternalUrl(p.sefaria_url ?? p.source_url);
        const openLbl =
          p.source_provider !== undefined &&
          p.source_provider !== "" &&
          p.source_provider !== "sefaria"
            ? dict.openExternalSource
            : dict.openSeferInSefaria(seferUi);
        const targetMid =
          p.target_maamar_id !== undefined &&
          p.target_maamar_id !== "" &&
          tocById[p.target_maamar_id] !== undefined
            ? p.target_maamar_id
            : null;
        const internalHref =
          targetMid !== null
            ? actions.buildMaamarUrl?.(targetMid) ?? `/maamar/${targetMid}`
            : "";
        const auditId = p.verification?.audit_id ?? "";
        const auditHref = actions.buildAuditUrl?.(auditId) ?? "#";
        const resolvedStance = resolveParallelStance(p);
        const stanceLbl = stanceLabelUi(uiLang, resolvedStance, false);
        const scopeLbl = scopeLabelUi(uiLang, p.scope);
        const isBioTrad = p.target_work.reliability === "biographical_tradition";
        const isDownstream =
          p.stratum === "downstream_reception" ||
          p.target_work.reliability === "downstream_reception";
        const hiddenByFilter =
          (activeStreamFilter !== "all" && streamKey !== activeStreamFilter) ||
          (activeCourtFilter !== "all" && courtId !== activeCourtFilter) ||
          (activeStanceFilter !== "all" && resolvedStance !== activeStanceFilter);
        const relType = p.relationship_type ?? "";
        const relLabel = relMap[relType] ?? relType;
        const blindTotal = p.verification?.blind_scores?.total ?? 0;
        const isDialecticalContrast =
          relType === "dialectical_contrast" ||
          resolvedStance === "plugta_counter_thesis" ||
          resolvedStance === "shared_kushya_divergent_terutz";
        const isDisputationOpen = openDisputationIds.has(p.parallel_id);
        const provingSeg = isDialecticalContrast
          ? maamar.segments.find((seg) => seg.seg_index === p.seg_index)
          : undefined;
        const smSegExcerpt = truncateAtWordBoundary(
          provingSeg?.source_nikud ?? provingSeg?.source_raw ?? "",
          320,
        );

        return (
          <div
            key={p.parallel_id}
            className={`iyun-card${hiddenByFilter ? " hidden" : ""}${isDialecticalContrast ? " is-dialectical" : ""}`}
            data-stream={streamKey}
            data-rel-type={relType !== "" ? relType : undefined}
            data-court={courtId !== "" ? courtId : undefined}
          >
            <div className="iyun-meta-row" dir={dir}>
              <div dir={dir}>
                <strong
                  dir="rtl"
                  style={{ fontFamily: "var(--font-makor)", fontSize: "1.08rem" }}
                >
                  {pRefUi}
                </strong>
                <span
                  dir={dir}
                  style={{
                    color: "var(--ink-muted)",
                    fontSize: "0.82rem",
                    marginInlineStart: "0.4rem",
                  }}
                >
                  (
                  <MasterNameButton
                    text={authorUi}
                    matchText={p.target_work.author_he ?? ""}
                    uiLang={uiLang}
                    dir={dir}
                  />
                  )
                </span>
              </div>

              <div
                dir={dir}
                style={{
                  display: "flex",
                  gap: "0.4rem",
                  alignItems: "center",
                  flexWrap: "wrap",
                }}
              >
                <span className={`stream-pill stream-${streamKey}`} dir={dir}>
                  {streamLbl}
                </span>
                {courtId !== "" && (
                  <span className="court-pill" dir={dir}>
                    {courtLabelUi(uiLang, courtId)}
                  </span>
                )}
                {isOral && (
                  <span className="oral-tradition-badge" dir={dir}>
                    {dict.oralTraditionBadge}
                  </span>
                )}
                <span className="seg-role-tag" dir={dir}>
                  {stanceLbl || relLabel}
                </span>
                {scopeLbl !== "" && p.scope === "maamar" && (
                  <span className="scope-maamar-badge" dir={dir}>
                    {scopeLbl}
                  </span>
                )}
                {isBioTrad && (
                  <span className="biographical-tradition-badge" dir={dir}>
                    {uiLang === "en" ? "[Biographical Tradition]" : "[מסורת תולדות]"}
                  </span>
                )}
                {isDownstream && (
                  <span className="downstream-reception-badge" dir={dir}>
                    {uiLang === "en" ? "Downstream Reception" : "המשך השיטה בדור שאחריו"}
                  </span>
                )}
                {isDialecticalContrast && (
                  <span className="stance-chip is-disagrees" dir={dir}>
                    {dict.stanceDisagrees}
                  </span>
                )}
                {p.explicit_author_self_ref === true && (
                  <span className="self-ref-badge" dir={dir}>
                    {dict.explicitSelfRefBadge}
                    {p.self_ref_cue_he !== undefined &&
                    p.self_ref_cue_he !== ""
                      ? ` · “${p.self_ref_cue_he}”`
                      : ""}
                  </span>
                )}
              </div>
            </div>

            {(p.shared_anchors?.length ?? 0) > 0 && (
              <div className="citation-chain-bar" dir={dir}>
                <span className="chain-role-lbl">
                  {dict.sharedAnchorsPrefix}
                </span>
                {(p.shared_anchors ?? []).map((sa) => (
                  <span key={sa} className="chain-chip" dir="ltr">
                    {sa}
                  </span>
                ))}
              </div>
            )}

            {p.guiding_question_he !== undefined &&
              p.guiding_question_he !== "" &&
              (uiLang === "en" ? (
                <div className="iyun-question">
                  <div className="card-label-head" dir="ltr">
                    {dict.guidingQuestionPrefix}
                  </div>
                  <div dir="rtl">{p.guiding_question_he}</div>
                </div>
              ) : (
                <div className="iyun-question" dir="rtl">
                  {dict.guidingQuestionPrefix} {p.guiding_question_he}
                </div>
              ))}

            <blockquote
              className={`iyun-quote${isBioTrad ? " is-biographical-quote" : ""}`}
              dir="rtl"
            >
              {isBioTrad
                ? formatBiographicalBracket(p.target_excerpt_he ?? "", true)
                : `”${p.target_excerpt_he ?? ""}“`}
            </blockquote>

            {isDialecticalContrast && isDisputationOpen && (
              <DisputationCompareView
                uiLang={uiLang}
                shemMiShmuelSide={{
                  headingHe: dict.disputationSmHeading,
                  headingEn: dict.disputationSmHeading,
                  sourceLabelHe: `${maamar.title.header_he} (אות ${intToGematria(p.seg_index)})`,
                  excerptHe: smSegExcerpt,
                  ...(provingSeg?.step_he !== undefined && provingSeg.step_he !== ""
                    ? { summaryHe: provingSeg.step_he }
                    : {}),
                }}
                contrastingSide={{
                  headingHe: dict.disputationContrastHeading,
                  headingEn: dict.disputationContrastHeading,
                  sourceLabelHe: pRefUi,
                  excerptHe: p.target_excerpt_he ?? "",
                  ...(p.one_line_note_he !== undefined && p.one_line_note_he !== ""
                    ? { summaryHe: p.one_line_note_he }
                    : {}),
                  ...(extHref !== "" ? { externalUrl: extHref } : {}),
                }}
                {...((p.divergent_terutz_he ?? p.guiding_question_he ?? "") !== ""
                  ? { stanceNoteHe: p.divergent_terutz_he ?? p.guiding_question_he ?? "" }
                  : {})}
                {...(p.disputed_phrase_he !== undefined && p.disputed_phrase_he !== ""
                  ? { disputedPhraseHe: p.disputed_phrase_he }
                  : {})}
              />
            )}

            {(p.also_in_anthology?.length ?? 0) > 0 && (
              <div className="anthology-collapse-note" dir={dir}>
                <bdi dir={dir}>{uiLang === "en" ? "Also cited in:" : "נדפס גם ב:"}</bdi>{" "}
                <span dir="rtl">{(p.also_in_anthology ?? []).join(" · ")}</span>
              </div>
            )}

            <SourceLicenseBar item={p} uiLang={uiLang} compact />

            <p className="iyun-body" dir="rtl">
              <strong className="biur-dh-bold">
                {p.dibur_hamatchil_he ?? ""} —{" "}
              </strong>
              {p.footnote_he ?? ""}
            </p>

            <div className="iyun-actions no-print" dir={dir}>
              {isDialecticalContrast && (
                <button
                  type="button"
                  className={`subtle-btn${isDisputationOpen ? " active" : ""}`}
                  dir={dir}
                  style={{
                    fontSize: "0.74rem",
                    padding: "0.2rem 0.6rem",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "4px",
                  }}
                  aria-expanded={isDisputationOpen}
                  data-toggle-disputation={p.parallel_id}
                  onClick={() => {
                    setOpenDisputationIds((prev) => {
                      const next = new Set(prev);
                      if (next.has(p.parallel_id)) {
                        next.delete(p.parallel_id);
                      } else {
                        next.add(p.parallel_id);
                      }
                      return next;
                    });
                  }}
                >
                  <DisputationIcon size={13} />
                  <span>
                    {isDisputationOpen
                      ? dict.disputationListBtn
                      : dict.disputationToggleBtn}
                  </span>
                </button>
              )}
              {internalHref !== "" && targetMid !== null && (
                <a
                  className="kinyan-reveal-btn"
                  style={{
                    padding: "0.2rem 0.6rem",
                    fontSize: "0.74rem",
                    textDecoration: "none",
                  }}
                  dir={dir}
                  href={internalHref}
                  data-nav-mid={targetMid}
                >
                  {dict.openInternalMaamar}
                </a>
              )}
              {extHref !== "" && (
                <>
                  <a
                    className="ext-link"
                    dir={dir}
                    href={extHref}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {openLbl}
                  </a>
                  <span>·</span>
                </>
              )}
              <a
                className="subtle-btn"
                dir={dir}
                style={{ fontSize: "0.72rem", padding: "0.18rem 0.5rem" }}
                href={auditHref}
                data-par-audit={auditId}
              >
                {dict.blindReportBtn(blindTotal)}
              </a>
              <button
                type="button"
                className="subtle-btn"
                dir={dir}
                style={{ fontSize: "0.72rem", padding: "0.18rem 0.5rem" }}
                data-report-parallel={p.parallel_id}
                onClick={() =>
                  actions.reportMistakeFromParallel?.(p.parallel_id)
                }
              >
                {dict.reportMistakeItemBtn}
              </button>
            </div>
          </div>
        );
      })}
    </section>
  );
});

interface RelatedThemesSectionProps {
  readonly memberThemes: readonly {
    readonly fullT: ThemeItem;
    readonly distinctive_contribution_he: string;
  }[];
  readonly uiLang: UiLang;
  readonly actions: Partial<AppBridgeActions>;
}

const RelatedThemesSection = memo(function RelatedThemesSection({
  memberThemes,
  uiLang,
  actions,
}: RelatedThemesSectionProps): ReactNode {
  if (memberThemes.length === 0) return null;
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  return (
    <div style={{ marginTop: "1.75rem" }}>
      <div className="sefer-divider-heading" dir={dir}>
        {dict.relatedThemesHeading}
      </div>
      <div className="locus-chips">
        {memberThemes.map(({ fullT, distinctive_contribution_he }) => (
          <a
            key={fullT.theme_id}
            className="locus-chip"
            dir="rtl"
            href={
              actions.buildThemesUrl?.(fullT.theme_id) ??
              `/themes/${fullT.theme_id}`
            }
            data-open-theme={fullT.theme_id}
          >
            <strong>{fullT.title_he}</strong>
            <div
              style={{
                color: "var(--ink-muted)",
                fontSize: "0.76rem",
                marginTop: "0.15rem",
              }}
            >
              {distinctive_contribution_he}
            </div>
          </a>
        ))}
      </div>
    </div>
  );
});

interface MaamarFooterNavProps {
  readonly prevM: TocEntry | undefined;
  readonly nextM: TocEntry | undefined;
  readonly uiLang: UiLang;
  readonly actions: Partial<AppBridgeActions>;
}

const MaamarFooterNav = memo(function MaamarFooterNav({
  prevM,
  nextM,
  uiLang,
  actions,
}: MaamarFooterNavProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  return (
    <footer className="maamar-footer-nav no-print" dir={dir}>
      <div>
        {prevM !== undefined && (
          <a
            className="subtle-btn"
            dir={dir}
            href={
              actions.buildMaamarUrl?.(prevM.maamar_id) ??
              `/maamar/${prevM.maamar_id}`
            }
            rel="prev"
            data-nav-mid={prevM.maamar_id}
            onPointerEnter={() => actions.prefetchMaamar?.(prevM.maamar_id)}
            onFocus={() => actions.prefetchMaamar?.(prevM.maamar_id)}
          >
            <span dir={dir}>{dict.prevMaamarPrefix}</span>{" "}
            <bdi dir="rtl">{prevM.header_he.slice(0, 38)}</bdi>
          </a>
        )}
      </div>
      <div>
        {nextM !== undefined && (
          <a
            className="subtle-btn"
            dir={dir}
            href={
              actions.buildMaamarUrl?.(nextM.maamar_id) ??
              `/maamar/${nextM.maamar_id}`
            }
            rel="next"
            data-nav-mid={nextM.maamar_id}
            onPointerEnter={() => actions.prefetchMaamar?.(nextM.maamar_id)}
            onFocus={() => actions.prefetchMaamar?.(nextM.maamar_id)}
          >
            <span dir={dir}>{dict.nextMaamarPrefix}</span>{" "}
            <bdi dir="rtl">{nextM.header_he.slice(0, 38)}</bdi>
            {uiLang === "en" ? " →" : " ←"}
          </a>
        )}
      </div>
    </footer>
  );
});

export const SeferReader = memo(function SeferReader(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const studyMode = useAppSelector((s) => s.studyMode);
  const readingLens = useAppSelector((s) => s.readingLens);
  const showInlineSubheadings = useAppSelector((s) => s.showInlineSubheadings);
  const showPivotBold = useAppSelector((s) => s.showPivotBold);
  const wordLookupMode = useAppSelector((s) => s.wordLookupMode);
  const isCompassOpen = useAppSelector((s) => s.isCompassOpen);
  const isBlueprintOpen = useAppSelector((s) => s.isBlueprintOpen);
  const blueprintUi = useBlueprintUiState();
  const pinnedPanes = useAppSelector((s) => s.pinnedPanes);
  const inlinePopinSegs = useAppSelector((s) => s.inlinePopinSegs);
  const sharedLayer = useAppSelector((s) => s.sharedLayer);
  const graph = useAppSelector((s) => s.graph);
  const manifest = useAppSelector((s) => s.manifest);
  const showNikud = useAppSelector((s) => s.showNikud);
  const showPunct = useAppSelector((s) => s.showPunct);
  const tocAxis = useAppSelector((s) => s.tocAxis);
  const tocQuery = useAppSelector((s) => s.tocQuery);
  const tocById = useAppSelector((s) => s.tocById);
  const tocIndexById = useAppSelector((s) => s.tocIndexById);
  const flatTocList = useAppSelector((s) => s.flatTocList);
  const themesById = useAppSelector((s) => s.themesById);
  const triadsByMaamarId = useAppSelector((s) => s.triadsByMaamarId);
  const loadingMaamarHeaderHe = useAppSelector((s) => s.loadingMaamarHeaderHe);
  const corpusError = useAppSelector((s) => s.corpusError);

  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const currentSegIndex = useAppSelector((s) => s.currentSegIndex);
  const currentSubSegIndex = useAppSelector((s) => s.currentSubSegIndex);
  const highlightedKushyaId = useAppSelector((s) => s.highlightedKushyaId);
  const kinyanRevealed = useAppSelector((s) => s.kinyanRevealed);
  const openNoteSegs = useAppSelector((s) => s.openNoteSegs);
  const returnTrail = useAppSelector((s) => s.returnTrail);
  const studyRevision = useAppSelector((s) => s.studyRevision);
  const [eraCardOpen, setEraCardOpen] = useState(false);
  const handleCloseEraCard = useCallback(() => {
    setEraCardOpen(false);
  }, []);
  const mistakeRevision = useAppSelector((s) => s.mistakeRevision);

  const deferredTocQuery = useDeferredValue(tocQuery);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const sheetRef = useRef<HTMLElement | null>(null);
  const previewTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const flashTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const revealedKey = serializeRevealedSet(kinyanRevealed);

  // Per-maamar memoized citation/parallel/self-ref groupings so SegmentMakor
  // props never churn on hover, bookmark, note, theme, drawer, or scroll-spy.
  const numberedCits = useMemo<readonly NumberedCitation[]>(
    () =>
      currentMaamar !== null
        ? (getNumberedCitations(currentMaamar))
        : [],
    [currentMaamar],
  );

  const notePointers = useMemo<Readonly<Record<string, number>>>(
    () => computeNoteToNotePointers(numberedCits),
    [numberedCits],
  );

  const allBlueprintMoves = useMemo<readonly BlueprintMoveSpec[]>(
    () => (currentMaamar !== null ? collectMaamarBlueprintMoves(currentMaamar) : []),
    [currentMaamar],
  );

  const bpMovesBySeg = useMemo<Readonly<Record<number, readonly BlueprintMoveSpec[]>>>(() => {
    const map: Record<number, BlueprintMoveSpec[]> = {};
    for (const mv of allBlueprintMoves) {
      let arr = map[mv.seg_index];
      if (arr === undefined) {
        arr = [];
        map[mv.seg_index] = arr;
      }
      arr.push(mv);
    }
    return map;
  }, [allBlueprintMoves]);

  useEffect(() => {
    resetBlueprintUiState();
    return () => {
      clearBlueprintCssHighlights();
    };
  }, [currentMaamar?.maamar_id]);

  useEffect(() => {
    if (typeof document === "undefined" || currentMaamar === null) return;
    const focusStepId = blueprintUi.hoveredStepId ?? blueprintUi.activeStepId;
    if (!isBlueprintOpen && focusStepId === null && !blueprintUi.spineSkimActive) {
      clearBlueprintCssHighlights();
      return;
    }
    syncBlueprintCssHighlights({
      rootEl: document,
      moves: allBlueprintMoves,
      focusStepId,
      spineSkimActive: blueprintUi.spineSkimActive,
      isKinyan: studyMode === "kinyan",
      kinyanRevealed,
    });
  }, [
    currentMaamar,
    allBlueprintMoves,
    isBlueprintOpen,
    blueprintUi.activeStepId,
    blueprintUi.hoveredStepId,
    blueprintUi.spineSkimActive,
    studyMode,
    kinyanRevealed,
    showNikud,
    showPunct,
  ]);

  useEffect(() => {
    if (typeof window === "undefined" || currentMaamar === null || allBlueprintMoves.length === 0) {
      return;
    }
    const applyDeepHash = (): void => {
      const parsed = parseBlueprintDeepLinkHash(window.location.hash);
      if (parsed === null) return;
      const targetMove = allBlueprintMoves.find((mv) => mv.step_id === parsed.stepId);
      if (!targetMove) return;
      if (!getAppBridgeSnapshot().isBlueprintOpen) {
        actions.toggleBlueprint?.();
      }
      setActiveBlueprintStep(parsed.stepId);
      requestAnimationFrame(() => {
        scrollBlueprintMoveIntoView(document, targetMove);
      });
    };
    applyDeepHash();
    window.addEventListener("hashchange", applyDeepHash);
    return () => {
      window.removeEventListener("hashchange", applyDeepHash);
    };
  }, [currentMaamar, allBlueprintMoves, actions]);

  const pivotRangesBySeg = useMemo<
    Readonly<Record<number, readonly { readonly start: number; readonly end: number }[]>>
  >(() => {
    if (!showPivotBold || currentMaamar === null) return {};
    const map: Record<number, readonly { readonly start: number; readonly end: number }[]> = {};
    for (const seg of currentMaamar.segments) {
      const ranges = findDiscoursePivotRanges(seg.source_raw);
      if (ranges.length > 0) map[seg.seg_index] = ranges;
    }
    return map;
  }, [currentMaamar, showPivotBold]);

  const topologyPath =
    manifest?.entrypoints.graph_topology ?? "data/indexes/graph_topology.json";
  const hasTopologyFile = hasDataModule(topologyPath);
  const { data: topologyDoc } = useQuery({
    ...graphTopologyQueryOptions(topologyPath),
    enabled: (isCompassOpen || readingLens >= 3) && hasTopologyFile,
  });

  const curSectionId = currentMaamar?.section_id ?? "";
  const graphDetailPattern =
    manifest?.entrypoints.graph_details_pattern ??
    "data/indexes/graph_details/{section_id}.json";
  const graphDetailPath =
    curSectionId !== ""
      ? graphDetailPattern.replace("{section_id}", curSectionId)
      : "";
  const hasGraphDetailFile =
    graphDetailPath !== "" && hasDataModule(graphDetailPath);
  const { data: sectionGraphDetail } = useQuery({
    ...graphDetailsQueryOptions(curSectionId || "none", graphDetailPath),
    enabled: (isCompassOpen || readingLens >= 3) && hasGraphDetailFile,
  });

  const crossYearPath =
    manifest?.entrypoints.cross_year_matrix ?? "data/indexes/cross_year_matrix.json";
  const hasCrossYearFile = hasDataModule(crossYearPath);
  const { data: crossYearDoc } = useQuery({
    ...crossYearMatrixQueryOptions(crossYearPath),
    enabled: readingLens >= 2 && hasCrossYearFile,
  });

  const sugyaDossiersPath =
    manifest?.entrypoints.sugya_dossiers ?? "data/indexes/sugya_dossiers.json";
  const hasSugyaDossiersFile = hasDataModule(sugyaDossiersPath);
  const sugyaDossiersQuery = useQuery({
    ...sugyaDossiersQueryOptions(sugyaDossiersPath),
    enabled: readingLens >= 3 && hasSugyaDossiersFile,
  });

  const blueprintMatchesPath =
    manifest?.entrypoints.blueprint_matches ?? "data/indexes/blueprint_matches.json";
  const hasBlueprintMatchesFile = hasDataModule(blueprintMatchesPath);
  const blueprintMatchesQuery = useQuery({
    ...blueprintMatchesQueryOptions(blueprintMatchesPath),
    enabled: readingLens >= 3 && hasBlueprintMatchesFile,
  });

  const [classicFolioMode, setClassicFolioMode] = useState(false);

  const dossiersById = useMemo<Readonly<Record<string, SugyaDossierEntry>>>(() => {
    const out: Record<string, SugyaDossierEntry> = {};
    for (const d of sugyaDossiersQuery.data?.dossiers ?? []) {
      out[d.dossier_id] = d;
    }
    return out;
  }, [sugyaDossiersQuery.data]);

  const crossYearSiblings = useMemo(
    () =>
      currentMaamar !== null && readingLens >= 2
        ? buildCrossYearSiblingsForMaamar(crossYearDoc, currentMaamar.maamar_id, [currentMaamar])
        : null,
    [crossYearDoc, currentMaamar, readingLens],
  );

  const correspondenceGroups = useMemo<readonly CorrespondenceGroupView[]>(() => {
    if (currentMaamar === null || readingLens < 2) return [];
    const cards = buildMaamarCorrespondenceCards(currentMaamar);
    return cards.map((card) => ({
      id: card.id,
      kind: card.kind,
      titleHe: card.titleHe,
      provenance: card.provenance,
      pairs: card.pairs.map((pair) => ({
        id: pair.id,
        sourceHe: pair.sourceClauseHe,
        targetHe: pair.targetClauseHe,
        segIndex: pair.segIndex,
        ...(pair.anchorTextHe !== undefined ? { anchorTextHe: pair.anchorTextHe } : {}),
      })),
    }));
  }, [currentMaamar, readingLens]);

  const effectiveGraphDoc = sectionGraphDetail ?? graph;

  const compassQuadrants = useMemo(
    () =>
      isCompassOpen && currentMaamar !== null
        ? buildCompassQuadrants(
            currentMaamar,
            tocById,
            effectiveGraphDoc,
            topologyDoc,
            actions.buildMaamarUrl,
            actions.buildTopicNodeUrl,
          )
        : {
            topRoots: [],
            rightPredecessors: [],
            leftEvolutions: [],
            bottomConcepts: [],
          },
    [
      actions.buildMaamarUrl,
      actions.buildTopicNodeUrl,
      currentMaamar,
      effectiveGraphDoc,
      isCompassOpen,
      tocById,
      topologyDoc,
    ],
  );

  const backlinks = useMemo(
    () =>
      readingLens >= 3 && currentMaamar !== null
        ? buildBacklinksForMaamar(
            currentMaamar,
            tocById,
            effectiveGraphDoc,
            topologyDoc,
          )
        : [],
    [currentMaamar, effectiveGraphDoc, readingLens, tocById, topologyDoc],
  );

  const sharedAnnsBySeg = useMemo(() => {
    if (sharedLayer === null || sharedLayer.maamarId !== currentMaamar?.maamar_id) {
      return {};
    }
    const grouped: Record<number, (typeof sharedLayer.items)[number][]> = {};
    for (const item of sharedLayer.items) {
      const list = grouped[item.segIndex] ?? [];
      list.push(item);
      grouped[item.segIndex] = list;
    }
    return grouped;
  }, [currentMaamar?.maamar_id, sharedLayer]);

  const citsBySeg = useMemo<Readonly<Record<number, readonly NumberedCitation[]>>>(
    () => {
      const grouped: Record<number, NumberedCitation[]> = {};
      for (const c of numberedCits) {
        const list = grouped[c.seg_index] ?? [];
        list.push(c);
        grouped[c.seg_index] = list;
      }
      return grouped;
    },
    [numberedCits],
  );

  const tier1Pars = useMemo<readonly Parallel[]>(
    () =>
      (currentMaamar?.parallels ?? []).filter(
        (p) => (p.tier ?? "iyun") === "iyun",
      ),
    [currentMaamar],
  );

  const tier2BySeg = useMemo<Readonly<Record<number, readonly Parallel[]>>>(
    () => {
      const grouped: Record<number, Parallel[]> = {};
      for (const p of currentMaamar?.parallels ?? []) {
        if (p.tier !== "ayen_od") continue;
        const k = p.seg_index;
        const list = grouped[k] ?? [];
        list.push(p);
        grouped[k] = list;
      }
      return grouped;
    },
    [currentMaamar],
  );

  const selfRefsBySeg = useMemo<Readonly<Record<number, readonly SelfRef[]>>>(
    () => {
      const grouped: Record<number, SelfRef[]> = {};
      for (const sr of currentMaamar?.self_refs ?? []) {
        const list = grouped[sr.seg_index] ?? [];
        list.push(sr);
        grouped[sr.seg_index] = list;
      }
      return grouped;
    },
    [currentMaamar],
  );

  const emptyCits = useMemo<readonly NumberedCitation[]>(() => [], []);
  const emptySelfRefs = useMemo<readonly SelfRef[]>(() => [], []);
  const emptyTier2 = useMemo<readonly Parallel[]>(() => [], []);

  const currentMaamarId = currentMaamar?.maamar_id ?? null;

  const [dismissedPathwayKey, setDismissedPathwayKey] = useState<string>("");

  // Compute per-maamar study & mistake lookups once per revision instead of scanning localStorage per segment
  const { bookmarkedSegs, notesBySeg, highlightsBySeg, isMaamarInStudyTable } = useMemo(() => {
    const bmSet = new Set<number>();
    const notesMap: Record<number, SegmentNote> = {};
    const hlMap: Record<number, readonly Highlight[]> = {};
    let inTable = false;
    if (currentMaamarId !== null && studyRevision >= 0) {
      inTable = getStudyTableItems().some((it) => it.id === `maamar:${currentMaamarId}`);
      for (const b of getBookmarks()) {
        if (b.maamarId === currentMaamarId && (b.subIndex ?? null) === null) {
          bmSet.add(b.segIndex);
        }
      }
      const prefix = `${currentMaamarId}:`;
      for (const [k, noteObj] of Object.entries(getAllNotes())) {
        if (k.startsWith(prefix)) {
          const segNum = Number(k.slice(prefix.length));
          if (Number.isFinite(segNum)) notesMap[segNum] = noteObj;
        }
      }
      for (const [k, hlList] of Object.entries(getAllHighlights())) {
        if (k.startsWith(prefix) && hlList.length > 0) {
          const segNum = Number(k.slice(prefix.length));
          if (Number.isFinite(segNum)) hlMap[segNum] = hlList;
        }
      }
    }
    return {
      bookmarkedSegs: bmSet,
      notesBySeg: notesMap,
      highlightsBySeg: hlMap,
      isMaamarInStudyTable: inTable,
    };
  }, [currentMaamarId, studyRevision]);

  const mistakeCountsBySeg = useMemo(() => {
    const counts = new Map<number, number>();
    if (currentMaamarId !== null && mistakeRevision >= 0) {
      for (const mk of getMistakes()) {
        if (mk.location.maamarId === currentMaamarId && mk.location.segIndex !== null) {
          counts.set(
            mk.location.segIndex,
            (counts.get(mk.location.segIndex) ?? 0) + 1,
          );
        }
      }
    }
    return counts;
  }, [currentMaamarId, mistakeRevision]);

  const buildCitHref = useCallback(
    (c: NumberedCitation, anchorIdx = 0): string => {
      if (currentMaamar === null) return "#";
      return (
        actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
          seg: c.seg_index,
          sub: findSubSegForCitation(currentMaamar, c, showPunct),
          footnote: String(c._num),
          anchor: anchorIdx > 0 ? anchorIdx : null,
          kushya: highlightedKushyaId,
          revealed: revealedKey,
        }) ?? "#"
      );
    },
    // `tocAxis`, `deferredTocQuery`, `studyMode` are read via `buildMaamarUrl`
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      actions,
      currentMaamar,
      showPunct,
      studyMode,
      readingLens,
      tocAxis,
      deferredTocQuery,
      highlightedKushyaId,
      revealedKey,
    ],
  );

  const subCitHrefMap = useMemo(() => {
    const map = new Map<
      number,
      (cit: NumberedCitation, anchorIdx: number) => string
    >();
    if (currentMaamar === null) return map;
    for (const seg of currentMaamar.segments) {
      for (const sub of seg.editorial?.sub_segments ?? []) {
        if (!map.has(sub.sub_index)) {
          map.set(sub.sub_index, (c, anchorIdx) =>
            actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
              seg: c.seg_index,
              sub: sub.sub_index,
              footnote: String(c._num),
              anchor: anchorIdx > 0 ? anchorIdx : null,
              kushya: highlightedKushyaId,
              revealed: revealedKey,
            }) ?? "#",
          );
        }
      }
    }
    return map;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [actions, currentMaamar, studyMode, readingLens, tocAxis, deferredTocQuery, highlightedKushyaId, revealedKey]);

  const getSubCitHref = useCallback(
    (subIndex: number) => subCitHrefMap.get(subIndex) ?? buildCitHref,
    [subCitHrefMap, buildCitHref],
  );

  const buildSelfRefHref = useCallback(
    (sr: SelfRef, segIndex: number): string => {
      if (currentMaamar === null) return "#";
      return (
        actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
          seg: segIndex,
          selfref: sr.self_ref_id,
          kushya: highlightedKushyaId,
          revealed: revealedKey,
        }) ?? "#"
      );
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [actions, currentMaamar, studyMode, tocAxis, deferredTocQuery, highlightedKushyaId, revealedKey],
  );

  const buildParallelHref = useCallback(
    (p: Parallel): string => {
      if (currentMaamar === null) return "#";
      return (
        actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
          seg: p.seg_index,
          parallel: p.parallel_id,
          kushya: highlightedKushyaId,
          revealed: revealedKey,
        }) ?? "#"
      );
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [actions, currentMaamar, studyMode, tocAxis, deferredTocQuery, highlightedKushyaId, revealedKey],
  );

  useEffect(() => {
    return () => {
      if (flashTimerRef.current !== null) {
        clearTimeout(flashTimerRef.current);
        flashTimerRef.current = null;
      }
    };
  }, []);

  const clearPreviewTimer = useCallback((): void => {
    if (previewTimerRef.current !== null) {
      clearTimeout(previewTimerRef.current);
      previewTimerRef.current = null;
    }
  }, []);

  const hidePreview = useCallback((): void => {
    clearPreviewTimer();
    hidePreviewPopover();
  }, [clearPreviewTimer]);

  const setCitationHover = useCallback((cid: string, active: boolean): void => {
    const sheet = sheetRef.current;
    if (sheet === null || cid === "") return;
    sheet.querySelectorAll<HTMLElement>(".cit-phrase").forEach((ph) => {
      const ids = (ph.dataset["citIds"] ?? "").split(" ");
      if (ids.includes(cid)) ph.classList.toggle("cit-hover", active);
    });
    sheet.querySelectorAll<HTMLElement>(".cit-sup").forEach((sup) => {
      if (sup.dataset["citId"] === cid) sup.classList.toggle("cit-hover", active);
    });
  }, []);

  const handlePointerOver = useCallback(
    (e: PointerEvent<HTMLElement>): void => {
      if (e.pointerType !== "mouse" && e.pointerType !== "pen") return;
      const targetEl = e.target as Element | null;
      if (targetEl === null) return;

      const trigger = targetEl.closest(".rt-abbr, .term-gloss, .text-typo");
      if (trigger !== null && trigger.closest(".self-ref-link") === null) {
        hidePreview();
        if (!isRtPopoverPinned()) {
          showInlinePopover(trigger, {
            pin: false,
            point: { x: e.clientX, y: e.clientY },
          });
        }
        return;
      }

      const citTarget = targetEl.closest<HTMLElement>(
        ".cit-phrase[data-cit-id], .cit-sup[data-cit-id], .heara-item[data-cit-id]",
      );
      if (citTarget !== null && currentMaamar !== null) {
        const cid = citTarget.dataset["citId"] ?? "";
        if (cid !== "") setCitationHover(cid, true);
        clearPreviewTimer();
        previewTimerRef.current = setTimeout(() => {
          const aIdx = Number(citTarget.dataset["anchorIdx"] ?? 0);
          const cit = (currentMaamar.citations ?? []).find(
            (c) => c.citation_id === cid,
          );
          if (cit === undefined) return;
          const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);
          const activeExtra =
            aIdx > 0 ? cit.extra_anchors?.[aIdx - 1] : undefined;
          const rawEx =
            (aIdx > 0 &&
            activeExtra?.excerpt_he !== undefined &&
            activeExtra.excerpt_he !== ""
              ? activeExtra.excerpt_he
              : cit.canonical_excerpt_he) ?? "";
          const activeQuoteSpans =
            aIdx > 0 ? activeExtra?.quote_spans : cit.quote_spans;
          const activeDiyukSpan = !(
            aIdx > 0 &&
            activeExtra?.excerpt_he !== undefined &&
            activeExtra.excerpt_he !== ""
          )
            ? cit.diyuk_check?.diyuk_span
            : null;
          const r = getLastLineAnchorRect(citTarget);
          const estH = 135;
          const placeAbove = window.innerHeight - r.bottom < estH + 16 && r.top > estH + 64;
          const top = placeAbove ? Math.max(56, r.top - estH - 6) : Math.min(window.innerHeight - estH - 12, r.bottom + 6);
          showPreviewPopover({
            visible: true,
            title: refUi,
            left: Math.round(
              Math.max(12, Math.min(window.innerWidth - 392, r.left)),
            ),
            top: Math.round(top),
            kind: "citation",
            sealStatus: getCitationSealStatus(cit),
            unavailableText: isSourceTextUnavailable(cit)
              ? getUiStrings(uiLang).hearaUnavailableHint
              : null,
            rawExcerpt: rawEx,
            quoteSpans: activeQuoteSpans,
            diyukSpan: activeDiyukSpan,
            snippetText: "",
          });
        }, 200);
      }

      const srTarget = targetEl.closest<HTMLElement>(
        ".self-ref-link[data-selfref-id]",
      );
      if (srTarget !== null && currentMaamar !== null) {
        const srid = srTarget.dataset["selfrefId"] ?? "";
        clearPreviewTimer();
        previewTimerRef.current = setTimeout(() => {
          const sr = (currentMaamar.self_refs ?? []).find(
            (s) => s.self_ref_id === srid,
          );
          if (sr === undefined) return;
          const targetMid =
            sr.target_maamar_id !== undefined &&
            sr.target_maamar_id !== "" &&
            tocById[sr.target_maamar_id] !== undefined
              ? sr.target_maamar_id
              : null;
          const targetToc = targetMid !== null ? tocById[targetMid] : undefined;
          const cachedTarget =
            targetMid !== null ? getAppBridgeSnapshot().maamarCache[targetMid] : undefined;
          const popTitle =
            targetToc?.header_he ?? sr.display_ref_he ?? sr.target_unit_ref ?? "";
          const rawEx =
            cachedTarget?.mavo?.summary_he ??
            targetToc?.one_line_summary_he ??
            sr.target_excerpt_he ??
            "";
          const snippet =
            rawEx.length > 260 ? `${rawEx.slice(0, 260)}…` : rawEx;
          const r = getLastLineAnchorRect(srTarget);
          const estH = 135;
          const placeAbove = window.innerHeight - r.bottom < estH + 16 && r.top > estH + 64;
          const top = placeAbove ? Math.max(56, r.top - estH - 6) : Math.min(window.innerHeight - estH - 12, r.bottom + 6);
          showPreviewPopover({
            visible: true,
            title: popTitle,
            left: Math.round(
              Math.max(12, Math.min(window.innerWidth - 392, r.left)),
            ),
            top: Math.round(top),
            kind: "selfref",
            sealStatus: "blind",
            unavailableText: null,
            rawExcerpt: "",
            quoteSpans: null,
            diyukSpan: null,
            snippetText: snippet,
          });
        }, 200);
      }

      const chip = targetEl.closest<HTMLElement>(
        ".seg-gloss-chip[data-gloss-id]",
      );
      const chipId = chip?.dataset["glossId"] ?? "";
      if (chipId !== "" && sheetRef.current !== null) {
        sheetRef.current
          .querySelectorAll(`[data-gloss-id="${cssEscapeId(chipId)}"]`)
          .forEach((node) => { node.classList.add("gloss-hover"); });
      }
    },
    [
      clearPreviewTimer,
      currentMaamar,
      hidePreview,
      setCitationHover,
      tocById,
      uiLang,
    ],
  );

  const handlePointerOut = useCallback(
    (e: PointerEvent<HTMLElement>): void => {
      if (e.pointerType !== "mouse" && e.pointerType !== "pen") return;
      const targetEl = e.target as Element | null;
      const relatedEl = e.relatedTarget as Element | null;
      if (targetEl === null) return;

      const citLeave = targetEl.closest<HTMLElement>(
        ".cit-phrase[data-cit-id], .cit-sup[data-cit-id], .heara-item[data-cit-id]",
      );
      if (citLeave !== null) {
        const cid = citLeave.dataset["citId"] ?? "";
        if (cid !== "") setCitationHover(cid, false);
        hidePreview();
      } else if (targetEl.closest(".self-ref-link[data-selfref-id]") !== null) {
        hidePreview();
      }

      const fromTrigger = targetEl.closest(
        ".rt-abbr, .term-gloss, .text-typo",
      );
      if (
        fromTrigger !== null &&
        fromTrigger.closest(".self-ref-link") === null
      ) {
        if (!isRtPopoverPinned()) {
          const rawTo = relatedEl?.closest(".rt-abbr, .term-gloss, .text-typo");
          const toTrigger =
            rawTo?.closest(".self-ref-link") === null
              ? rawTo
              : null;
          if (toTrigger === null) {
            hideRtPopover();
          }
        }
        return;
      }

      const fromChip = targetEl.closest<HTMLElement>(
        ".seg-gloss-chip[data-gloss-id]",
      );
      if (fromChip !== null) {
        const toChip = relatedEl?.closest<HTMLElement>(
          ".seg-gloss-chip[data-gloss-id]",
        );
        const chipId = fromChip.dataset["glossId"] ?? "";
        if (toChip !== fromChip && chipId !== "" && sheetRef.current !== null) {
          sheetRef.current
            .querySelectorAll(`[data-gloss-id="${cssEscapeId(chipId)}"]`)
            .forEach((node) => { node.classList.remove("gloss-hover"); });
        }
      }
    },
    [hidePreview, setCitationHover],
  );

  const handleFocus = useCallback((e: FocusEvent<HTMLElement>): void => {
    if (isRtPopoverPinned()) return;
    const trigger = (e.target as Element | null)?.closest(
      ".rt-abbr, .term-gloss, .text-typo",
    );
    if (
      trigger?.closest(".self-ref-link") === null &&
      trigger.matches(":focus-visible")
    ) {
      showInlinePopover(trigger, { pin: false });
    }
  }, []);

  const handleBlur = useCallback((e: FocusEvent<HTMLElement>): void => {
    if (isRtPopoverPinned()) return;
    const fromTrigger = (e.target as Element | null)?.closest(
      ".rt-abbr, .term-gloss, .text-typo",
    );
    const insideSelfRef = fromTrigger?.closest(".self-ref-link") ?? null;
    if (fromTrigger === undefined || fromTrigger === null || insideSelfRef !== null) {
      return;
    }
    const related = e.relatedTarget;
    const rawTo = related?.closest(".rt-abbr, .term-gloss, .text-typo");
    const toTrigger =
      rawTo?.closest(".self-ref-link") === null
        ? rawTo
        : null;
    if (toTrigger === null) {
      hideRtPopover();
    }
  }, []);

  const handleClick = useCallback(
    (e: MouseEvent<HTMLElement>): void => {
      const targetEl = e.target as Element | null;
      if (targetEl === null) return;

      const activeSel = typeof window !== "undefined" ? window.getSelection() : null;
      const hasRangeSelection =
        activeSel !== null && !activeSel.isCollapsed && activeSel.toString().trim().length >= 2;
      if (
        !hasRangeSelection &&
        (e.altKey || wordLookupMode) &&
        e.button === 0 &&
        !e.ctrlKey &&
        !e.metaKey &&
        targetEl.closest(
          "button, .cit-sup, .heara-item, .ayen-od-link, .seg-tool-btn, .seg-num-pill",
        ) === null
      ) {
        const hit = extractClickedHebrewWord(e);
        if (hit !== null) {
          e.preventDefault();
          e.stopPropagation();
          hidePreview();
          const segObj = currentMaamar?.segments.find(
            (s) => s.seg_index === hit.segIndex,
          );
          actions.openWordLookup?.({
            ...hit,
            ...(segObj?.sefaria_segment_ref !== undefined
              ? { sefariaRef: segObj.sefaria_segment_ref }
              : {}),
          });
          return;
        }
      }

      const trigger = targetEl.closest(".rt-abbr, .term-gloss, .text-typo");
      if (trigger !== null && trigger.closest(".self-ref-link") === null) {
        if (
          e.button !== 0 ||
          e.ctrlKey ||
          e.metaKey ||
          e.shiftKey ||
          e.altKey
        ) {
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        hidePreview();
        showInlinePopover(trigger, {
          pin: true,
          point: { x: e.clientX, y: e.clientY },
        });
        return;
      }

      const hearaJump = targetEl.closest<HTMLElement>(
        ".heara-item[data-cit-id] .heara-num, .heara-item[data-cit-id] .heara-ref",
      );
      if (
        hearaJump !== null &&
        e.button === 0 &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.shiftKey &&
        !e.altKey
      ) {
        const item = hearaJump.closest<HTMLElement>(".heara-item[data-cit-id]");
        const cid = item?.dataset["citId"] ?? "";
        const sheet = sheetRef.current;
        if (cid !== "" && sheet !== null) {
          const escaped = cssEscapeId(cid);
          const allMatches = Array.from(
            sheet.querySelectorAll<HTMLElement>(".cit-phrase"),
          ).filter((ph) =>
            (ph.dataset["citIds"] ?? ph.dataset["citId"] ?? "").split(" ").includes(cid),
          );
          const firstRef =
            allMatches[0] ??
            sheet.querySelector<HTMLElement>(
              `.cit-phrase[data-cit-id="${escaped}"], .cit-sup[data-cit-id="${escaped}"]`,
            );
          if (firstRef !== null) {
            e.preventDefault();
            e.stopPropagation();
            hidePreview();
            if (flashTimerRef.current !== null) {
              clearTimeout(flashTimerRef.current);
              flashTimerRef.current = null;
            }
            actions.closeDrawerByNav?.();
            sheet.querySelectorAll(".cit-active, .cit-flash").forEach((el) => {
              el.classList.remove("cit-active", "cit-flash");
            });
            for (const ph of allMatches) {
              ph.classList.add("cit-active", "cit-flash");
            }
            sheet
              .querySelectorAll<HTMLElement>(`.cit-sup[data-cit-id="${escaped}"]`)
              .forEach((sup) => {
                sup.classList.add("cit-active", "cit-flash");
              });
            const prefersReduced = window.matchMedia(
              "(prefers-reduced-motion: reduce)",
            ).matches;
            firstRef.scrollIntoView({
              behavior: prefersReduced ? "auto" : "smooth",
              block: "center",
            });
            flashTimerRef.current = setTimeout(() => {
              flashTimerRef.current = null;
              sheetRef.current?.querySelectorAll(".cit-flash").forEach((el) => {
                el.classList.remove("cit-flash");
              });
            }, 1800);
            return;
          }
        }
      }

      const citTarget = targetEl.closest<HTMLElement>(
        ".cit-phrase[data-cit-id], .cit-sup[data-cit-id], .heara-item[data-cit-id]",
      );
      if (citTarget !== null) {
        hidePreview();
        setSlipAnchorEl(citTarget);
        const ids = (citTarget.dataset["citIds"] ?? "").split(" ").filter(Boolean);
        setSlipOverlapCitIds(ids);
        const isPlainClick =
          e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey;
        const cid = citTarget.dataset["citId"] ?? "";
        if (isPlainClick && cid !== "") {
          triggerSlipPulseIfOpen({ kind: "cit", id: cid });
        }
        return;
      }

      const parTarget = targetEl.closest<HTMLElement>(
        ".ayen-od-link[data-par-id], .self-ref-link[data-selfref-id]",
      );
      if (parTarget !== null) {
        hidePreview();
        setSlipAnchorEl(parTarget);
        setSlipOverlapCitIds([]);
        const isPlainClick =
          e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey;
        if (isPlainClick) {
          const parId = parTarget.dataset["parId"] ?? "";
          const srId = parTarget.dataset["selfrefId"] ?? "";
          if (parId !== "") {
            triggerSlipPulseIfOpen({ kind: "par", id: parId });
          } else if (srId !== "") {
            triggerSlipPulseIfOpen({ kind: "sr", id: srId });
          }
        }
        return;
      }

      const chip = targetEl.closest<HTMLElement>(
        ".seg-gloss-chip[data-gloss-id]",
      );
      const chipId = chip?.dataset["glossId"] ?? "";
      if (chipId !== "" && sheetRef.current !== null) {
        const inlineEl = sheetRef.current.querySelector(
          `.term-gloss[data-gloss-id="${cssEscapeId(chipId)}"]`,
        );
        if (inlineEl === null) return;
        const rect = getAnchorRect(inlineEl);
        const topSafe =
          (document.querySelector(".top-bar")?.getBoundingClientRect().bottom ??
            0) + 6;
        const isVisible =
          rect.bottom > topSafe && rect.top < window.innerHeight - 12;
        if (isVisible) {
          e.stopPropagation();
          hidePreview();
          showInlinePopover(inlineEl, {
            pin: true,
            point: {
              x: rect.left + rect.width / 2,
              y: rect.top + rect.height / 2,
            },
          });
        } else {
          hideRtPopover();
          inlineEl.scrollIntoView({ behavior: "smooth", block: "center" });
          pulseGlossGroup(chipId);
        }
      }
    },
    [actions, currentMaamar?.segments, hidePreview, wordLookupMode],
  );

  const handleKeyDown = useCallback((e: KeyboardEvent<HTMLElement>): void => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const targetEl = e.target as Element | null;
    if (targetEl === null) return;

    const trigger = targetEl.closest(".rt-abbr, .term-gloss, .text-typo");
    if (trigger !== null && trigger.closest(".self-ref-link") === null) {
      e.preventDefault();
      e.stopPropagation();
      showInlinePopover(trigger, { pin: true });
      return;
    }
    const chip = targetEl.closest<HTMLElement>(
      ".seg-gloss-chip[data-gloss-id]",
    );
    if (chip !== null) {
      e.preventDefault();
      e.stopPropagation();
      chip.click();
    }
  }, []);

  const handleRevealSeg = useCallback(
    (sIdx: number) => actions.revealKinyanKey?.(`seg-${String(sIdx)}`),
    [actions],
  );
  const handleToggleBookmark = useCallback(
    (sIdx: number) => actions.toggleBookmarkSeg?.(sIdx),
    [actions],
  );
  const handleToggleNote = useCallback(
    (sIdx: number) => actions.toggleNoteSeg?.(sIdx),
    [actions],
  );
  const handleSaveNote = useCallback(
    (sIdx: number, text: string) => actions.saveNoteSeg?.(sIdx, text),
    [actions],
  );
  const handleDeleteNote = useCallback(
    (sIdx: number) => actions.deleteNoteSeg?.(sIdx),
    [actions],
  );
  const handleCancelNote = useCallback(
    (sIdx: number) => actions.cancelNoteSeg?.(sIdx),
    [actions],
  );
  const handleRemoveHighlight = useCallback(
    (sIdx: number, text: string) => actions.removeHighlightSeg?.(sIdx, text),
    [actions],
  );
  const handleCopySeg = useCallback(
    (rawText: string, sIdx: number) =>
      actions.copySegmentWithAttribution?.(rawText, sIdx),
    [actions],
  );
  const handleReportSeg = useCallback(
    (sIdx: number) => actions.reportMistakeFromSegment?.(sIdx),
    [actions],
  );
  const handleUnpinPopin = useCallback(
    (paneId: string, sIdx: number) => actions.unpinStudyPane?.(paneId, sIdx),
    [actions],
  );

  const renderSheetBody = (): ReactNode => {
    if (corpusError !== null) {
      return (
        <div className="loading-state" dir={dir}>
          {dict.loadError(corpusError)}
        </div>
      );
    }

    if (loadingMaamarHeaderHe !== null && currentMaamar === null) {
      return (
        <div className="loading-state" dir={dir}>
          {dict.loadingMaamarPrefix}{" "}
          <bdi dir="rtl">{loadingMaamarHeaderHe}</bdi>...
        </div>
      );
    }

    if (currentMaamar === null) {
      return (
        <div className="loading-state" dir={dir}>
          {dict.loadingCorpus}
        </div>
      );
    }

    const m = currentMaamar;
    const tocEntry = tocById[m.maamar_id];

    const kushyos = m.mavo?.kushyos ?? [];
    const activeKushya = kushyos.find(
      (k) => k.kushya_id === highlightedKushyaId,
    );
    const kushyaSeg = activeKushya?.raised_in_seg ?? null;
    const tirutzSegs = new Set(activeKushya?.resolved_in_segs ?? []);

    const isKinyan = studyMode === "kinyan";
    const mavoVeiled = isKinyan && !kinyanRevealed.has("mavo");

    const triad = triadsByMaamarId[m.maamar_id];
    const curIdx = tocIndexById[m.maamar_id];
    const prevM = curIdx !== undefined && curIdx > 0 ? flatTocList[curIdx - 1] : undefined;
    const nextM =
      curIdx !== undefined && curIdx + 1 < flatTocList.length
        ? flatTocList[curIdx + 1]
        : undefined;

    const memberThemes: {
      readonly fullT: ThemeItem;
      readonly distinctive_contribution_he: string;
    }[] = [];
    for (const tm of m.theme_memberships ?? []) {
      const fullT = themesById[tm.theme_id];
      if (fullT !== undefined) {
        memberThemes.push({
          fullT,
          distinctive_contribution_he: tm.distinctive_contribution_he ?? "",
        });
      }
    }

    const folioRight = dict.folioSecYear(
      tocEntry?.section_title_he ?? "",
      m.year.hebrew,
      sectionTitleUi(uiLang, m.section_id, tocEntry?.section_title_he ?? ""),
      m.year.numeric,
    );
    const occChipText = formatOccasionUi(
      uiLang,
      m.occasion.label_he,
      m.year.numeric,
    );
    const eraChipText = eraLabelUi(
      uiLang,
      m.year.historical_era ?? "",
      m.year.era_label_he ?? "",
    );

    const chCount = m.provenance?.chapter_maamar_count ?? 0;
    const chIdx = m.provenance?.maamar_index_in_chapter ?? 0;
    const lastTrail =
      returnTrail.length > 0 ? returnTrail[returnTrail.length - 1] : undefined;
    const pinnedKushya = activeKushya ?? kushyos[0];
    const showMavo = readingLens >= 2 || isKinyan;
    const isLensClean = !isKinyan && readingLens === 0;
    const activeSharedLayer =
      sharedLayer !== null && sharedLayer.maamarId === m.maamar_id
        ? sharedLayer
        : null;
    const qrTargetUrl =
      (typeof window !== "undefined" ? window.location.origin : "https://shem-mishmuel.org") +
      (actions.buildMaamarUrl?.(m.maamar_id) ?? `/maamar/${m.maamar_id}`);
    const qrPath = getQrPathForUrl(qrTargetUrl);

    return (
      <>
        {(() => {
          let activeThemeId = "";
          if (typeof window !== "undefined") {
            const urlTheme = new URLSearchParams(window.location.search).get("theme") ?? "";
            let storedTheme: string;
            try {
              storedTheme = sessionStorage.getItem("sm_active_theme_pathway") ?? "";
            } catch {
              storedTheme = "";
            }
            activeThemeId = urlTheme || storedTheme;
          }
          const activeTheme = activeThemeId !== "" ? themesById[activeThemeId] : undefined;
          const stepIdx =
            activeTheme?.study_pathway.findIndex((st) => st.maamar_id === m.maamar_id) ?? -1;
          const pathwayDismissKey = `${activeThemeId}:${m.maamar_id}`;
          if (
            activeTheme === undefined ||
            stepIdx < 0 ||
            dismissedPathwayKey === pathwayDismissKey
          ) {
            return null;
          }
          const prevStep = stepIdx > 0 ? activeTheme.study_pathway[stepIdx - 1] : undefined;
          const nextStep =
            stepIdx + 1 < activeTheme.study_pathway.length
              ? activeTheme.study_pathway[stepIdx + 1]
              : undefined;
          return (
            <div
              className="return-trail-bar no-print"
              data-theme-pathway-banner={activeTheme.theme_id}
              dir={dir}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                <strong>
                  {uiLang === "en"
                    ? `Pathway (${String(stepIdx + 1)}/${String(activeTheme.study_pathway.length)}):`
                    : `חבורה (${intToGematria(stepIdx + 1)}/${intToGematria(activeTheme.study_pathway.length)}):`}
                </strong>
                <a
                  href={actions.buildThemesUrl?.(activeTheme.theme_id) ?? `/themes/${activeTheme.theme_id}`}
                  className="return-trail-btn"
                  dir="rtl"
                >
                  {formatHebrewYearDisplay(activeTheme.title_he)}
                </a>
                {prevStep !== undefined && (
                  <a
                    href={actions.buildMaamarUrl?.(prevStep.maamar_id) ?? `/maamar/${prevStep.maamar_id}`}
                    className="subtle-btn"
                    data-pathway-prev={prevStep.maamar_id}
                    style={{ fontSize: "0.75rem", padding: "0.14rem 0.45rem" }}
                  >
                    {uiLang === "en" ? "← Prev Step" : "→ שלב קודם"}
                  </a>
                )}
                {nextStep !== undefined && (
                  <a
                    href={actions.buildMaamarUrl?.(nextStep.maamar_id) ?? `/maamar/${nextStep.maamar_id}`}
                    className="subtle-btn"
                    data-pathway-next={nextStep.maamar_id}
                    style={{ fontSize: "0.75rem", padding: "0.14rem 0.45rem" }}
                  >
                    {uiLang === "en" ? "Next Step →" : "שלב הבא ←"}
                  </a>
                )}
              </span>
              <button
                type="button"
                className="seg-tool-btn"
                data-dismiss-pathway="1"
                aria-label={dict.closeAria}
                onClick={() => {
                  try {
                    sessionStorage.removeItem("sm_active_theme_pathway");
                  } catch {
                    // ignore
                  }
                  setDismissedPathwayKey(pathwayDismissKey);
                }}
              >
                <CloseIcon size={14} />
              </button>
            </div>
          );
        })()}
        {activeSharedLayer !== null && (
          <div className="shared-layer-banner no-print" dir={dir}>
            <span>
              <strong>
                {dict.sharedLayerBannerLead(activeSharedLayer.items.length)}
              </strong>
            </span>
            <div style={{ display: "inline-flex", gap: "0.4rem" }}>
              <button
                type="button"
                className="kinyan-reveal-btn"
                onClick={() => actions.importSharedLayer?.()}
              >
                {dict.sharedLayerImportBtn}
              </button>
              <button
                type="button"
                className="subtle-btn"
                onClick={() => actions.dismissSharedLayer?.()}
              >
                {dict.sharedLayerDismissBtn}
              </button>
            </div>
          </div>
        )}

        <CompassEgoGraph
          isOpen={isCompassOpen}
          centerTitleHe={m.title.header_he}
          centerSubHe={occChipText}
          quadrants={compassQuadrants}
          uiLang={uiLang}
          onClose={() => actions.toggleCompass?.()}
          currentMaamar={m}
          tocById={tocById}
          graphDoc={effectiveGraphDoc}
          topologyDoc={topologyDoc}
        />

        {lastTrail !== undefined && (
          <div className="return-trail-bar no-print" dir={dir}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
              <ReturnTrailIcon size={14} />
              {dict.returnToLabel}{" "}
              <a
                href={
                  actions.buildMaamarUrl?.(lastTrail.maamarId, {
                    seg: lastTrail.segIndex,
                    sub: lastTrail.subIndex,
                  }) ?? `/maamar/${lastTrail.maamarId}`
                }
                className="return-trail-btn"
                data-return-trail="1"
                dir="rtl"
                onClick={(e) => {
                  e.preventDefault();
                  actions.navigateReturnTrail?.();
                }}
              >
                {lastTrail.titleHe}
              </a>
            </span>
            <button
              type="button"
              className="seg-tool-btn"
              data-clear-trail="1"
              aria-label={dict.cancelBtn}
              onClick={() => actions.clearReturnTrail?.()}
            >
              <CloseIcon size={14} />
            </button>
          </div>
        )}

        <div className="running-folio-head" dir={dir}>
          <span dir={dir}>{folioRight}</span>
          <span className="folio-center-title" dir={dir}>
            {dict.folioCenterTitle}
          </span>
          <span dir={dir}>{occChipText}</span>
        </div>

        <header className="maamar-title-banner">
          <div className="maamar-occasion-chips" dir={dir}>
            <span className="occ-chip" dir={dir}>
              {occChipText}
            </span>
            <button
              type="button"
              className="occ-chip era era-chip-btn"
              aria-expanded={eraCardOpen}
              aria-controls="era-context-card"
              dir={dir}
              onClick={() => {
                setEraCardOpen((prev) => !prev);
              }}
            >
              {eraChipText}
            </button>
            <button
              type="button"
              className={`occ-chip era-chip-btn no-print${isMaamarInStudyTable ? " active" : ""}`}
              data-study-table-pin="1"
              aria-pressed={isMaamarInStudyTable}
              dir={dir}
              onClick={() => {
                const cardId = `maamar:${m.maamar_id}`;
                if (isMaamarInStudyTable) {
                  removeStudyTableItem(cardId);
                  bumpStudyRevision();
                  actions.showToast?.(
                    uiLang === "en" ? "Removed from Study Table" : "הוסר משולחן הלימוד",
                  );
                  return;
                }
                const firstSeg = m.segments.find((s) => s.discourse_role !== "year_header");
                const textHe =
                  m.mavo?.core_yesod?.statement_he.trim() ||
                  firstSeg?.source_raw.slice(0, 260) ||
                  m.title.header_he;
                addStudyTableItem({
                  id: cardId,
                  kind: "segment",
                  maamarId: m.maamar_id,
                  segIndex: firstSeg?.seg_index ?? 1,
                  titleHe: m.title.header_he,
                  textHe,
                  ...(tocEntry?.sefaria_ref ? { sourceRef: tocEntry.sefaria_ref } : {}),
                  sourceRefHe: m.title.header_he,
                  url: actions.buildMaamarUrl?.(m.maamar_id) ?? `/maamar/${m.maamar_id}`,
                });
                bumpStudyRevision();
                actions.showToast?.(uiLang === "en" ? "Pinned to Study Table" : "נוסף לשולחן הלימוד");
              }}
            >
              {isMaamarInStudyTable
                ? uiLang === "en"
                  ? "✓ On Study Table"
                  : "✓ בשולחן"
                : uiLang === "en"
                  ? "+ Study Table"
                  : "+ לשולחן"}
            </button>
            {chCount > 1 && chIdx > 0 && (
              <span className="occ-chip sibling" dir={dir}>
                {dict.chapterSiblingBadge(chIdx, chCount)}
              </span>
            )}
            {crossYearSiblings !== null &&
              crossYearSiblings.totalSiblingCount > 0 &&
              crossYearSiblings.primaryGroupId !== undefined && (
                <a
                  className="occ-chip cross-year-badge no-print"
                  data-cross-year-badge="1"
                  data-cross-year-group-id={crossYearSiblings.primaryGroupId}
                  href={
                    actions.buildTopicsUrl?.("river", crossYearSiblings.primaryGroupId) ??
                    `/topics/river?q=${encodeURIComponent(crossYearSiblings.primaryGroupId)}`
                  }
                  title={dict.moreYearsOnSourceTitle}
                  dir={dir}
                >
                  <RiverIcon size={13} />
                  <span>{dict.moreYearsOnSourceBadge(crossYearSiblings.totalSiblingCount)}</span>
                </a>
              )}
          </div>
          <h2 className="maamar-display-title" dir="rtl">
            {m.title.header_he}
          </h2>
          {m.title.subtitle_he !== undefined && m.title.subtitle_he !== "" && (
            <p className="maamar-display-subtitle" dir="rtl">
              {m.title.subtitle_he}
            </p>
          )}
          <div className="print-only-qr" aria-hidden="true">
            <svg
              width="66"
              height="66"
              viewBox={`0 0 ${String(qrPath.size)} ${String(qrPath.size)}`}
              shapeRendering="crispEdges"
            >
              <rect
                width={qrPath.size}
                height={qrPath.size}
                fill="#ffffff"
              />
              <path d={qrPath.pathD} fill="#111111" />
            </svg>
            <div className="print-qr-caption">{dict.printQrCaption}</div>
          </div>
        </header>

        <EraContextPopover
          open={eraCardOpen}
          onClose={handleCloseEraCard}
          eraId={m.year.historical_era ?? ""}
          yearNumeric={m.year.numeric}
          sectionId={m.section_id}
        />

        {showMavo && (
          <>
            <MavoSection
              maamar={m}
              uiLang={uiLang}
              isKinyan={isKinyan}
              mavoVeiled={mavoVeiled}
              highlightedKushyaId={highlightedKushyaId}
              currentSegIndex={currentSegIndex}
              currentSubSegIndex={currentSubSegIndex}
              revealedKey={revealedKey}
              actions={actions}
            />

            {m.mavo !== undefined && (
              <div className="mavo-fleuron" aria-hidden="true">
                · · ·
              </div>
            )}

            {correspondenceGroups.length > 0 && (!isKinyan || !mavoVeiled) && (
              <CorrespondenceCard
                key={m.maamar_id}
                groups={correspondenceGroups}
                uiLang={uiLang}
              />
            )}
          </>
        )}

        {isKinyan && (
          <div className="kinyan-toolbar-strip no-print" dir={dir}>
            {pinnedKushya !== undefined ? (
              <div className="kinyan-pinned-kushya" dir="rtl">
                <strong>{dict.kinyanPinnedPrefix}</strong>{" "}
                {pinnedKushya.question_he}
              </div>
            ) : (
              <div className="kinyan-pinned-kushya" dir={dir}>
                {dict.modeKinyan}
              </div>
            )}
            <div className="kinyan-toolbar-btns">
              <button
                type="button"
                className="subtle-btn"
                data-kinyan-action="reveal-all"
                onClick={() => actions.setKinyanAllRevealed?.(true)}
              >
                {dict.kinyanRevealAll}
              </button>
              <button
                type="button"
                className="subtle-btn"
                data-kinyan-action="reset"
                onClick={() => actions.setKinyanAllRevealed?.(false)}
              >
                {dict.kinyanResetAll}
              </button>
            </div>
          </div>
        )}

        <div className={`segments-stream${blueprintUi.spineSkimActive ? " is-spine-skim" : ""}`}>
          {m.segments.map((seg) => {
            const sIdx = seg.seg_index;
            const isYearHdr =
              seg.discourse_role === "year_header" &&
              seg.source_raw.length < 40;
            const hlClass =
              sIdx === kushyaSeg
                ? "highlighted-kushya"
                : tirutzSegs.has(sIdx)
                  ? "highlighted-tirutz"
                  : "";
            const opened = isKinyan
              ? kinyanRevealed.has(`seg-${String(sIdx)}`)
              : !isLensClean || kinyanRevealed.has(`seg-${String(sIdx)}`);
            const showSegCitations = readingLens >= 2 || isKinyan;
            const isBookmarked = !isYearHdr && bookmarkedSegs.has(sIdx);
            const segMistakeCount = !isYearHdr ? (mistakeCountsBySeg.get(sIdx) ?? 0) : 0;
            const segNote = !isYearHdr ? (notesBySeg[sIdx] ?? null) : null;
            const isNoteOpen =
              !isYearHdr &&
              openNoteSegs.has(`${m.maamar_id}:${String(sIdx)}`);
            const segHighlights = !isYearHdr
              ? (highlightsBySeg[sIdx] ?? EMPTY_HIGHLIGHTS)
              : EMPTY_HIGHLIGHTS;
            const segHref =
              actions.buildMaamarUrl?.(m.maamar_id, {
                seg: sIdx,
                sub: null,
                kushya: highlightedKushyaId,
              }) ?? `/maamar/${m.maamar_id}/${String(sIdx)}`;

            return (
              <SegmentCard
                key={`${m.maamar_id}-${String(sIdx)}`}
                maamarId={m.maamar_id}
                segment={seg}
                citations={
                  showSegCitations ? (citsBySeg[sIdx] ?? emptyCits) : emptyCits
                }
                selfRefs={
                  showSegCitations
                    ? (selfRefsBySeg[sIdx] ?? emptySelfRefs)
                    : emptySelfRefs
                }
                tier2Pars={tier2BySeg[sIdx] ?? emptyTier2}
                tocById={tocById}
                uiLang={uiLang}
                studyMode={studyMode}
                readingLens={readingLens}
                showInlineSubheadings={showInlineSubheadings}
                {...(pivotRangesBySeg[sIdx] !== undefined
                  ? { pivotRanges: pivotRangesBySeg[sIdx] }
                  : {})}
                {...(bpMovesBySeg[sIdx] !== undefined
                  ? { blueprintMoves: bpMovesBySeg[sIdx] }
                  : {})}
                showBlueprintRail={
                  isBlueprintOpen ||
                  blueprintUi.activeStepId !== null ||
                  blueprintUi.spineSkimActive
                }
                kinyanRevealed={kinyanRevealed}
                {...(inlinePopinSegs[sIdx] !== undefined
                  ? { inlinePopins: inlinePopinSegs[sIdx] }
                  : {})}
                {...(sharedAnnsBySeg[sIdx] !== undefined
                  ? { sharedAnnotations: sharedAnnsBySeg[sIdx] }
                  : {})}
                showNikud={showNikud}
                showPunct={showPunct}
                opened={opened}
                hlClass={hlClass}
                isActiveSeg={currentSegIndex === sIdx}
                activeSubSegIndex={
                  currentSegIndex === sIdx ? currentSubSegIndex : null
                }
                isBookmarked={isBookmarked}
                mistakeCount={segMistakeCount}
                note={segNote}
                isNoteOpen={isNoteOpen}
                highlights={segHighlights}
                segHref={segHref}
                buildCitHref={buildCitHref}
                buildSubCitHref={getSubCitHref}
                buildSelfRefHref={buildSelfRefHref}
                buildParallelHref={buildParallelHref}
                onRevealSeg={handleRevealSeg}
                onToggleBookmark={handleToggleBookmark}
                onToggleNoteOpen={handleToggleNote}
                onSaveNote={handleSaveNote}
                onDeleteNote={handleDeleteNote}
                onCancelNote={handleCancelNote}
                onRemoveHighlight={handleRemoveHighlight}
                onCopySeg={handleCopySeg}
                onReportSeg={handleReportSeg}
                onUnpinPopin={handleUnpinPopin}
              />
            );
          })}
        </div>

        {readingLens >= 1 && !isKinyan && (
          <div className="folio-band-mode-bar no-print" dir={dir}>
            <button
              type="button"
              className={`subtle-btn${classicFolioMode ? " active" : ""}`}
              data-toggle-classic-folio="1"
              aria-pressed={classicFolioMode}
              onClick={() => { setClassicFolioMode((v) => !v); }}
            >
              {uiLang === "en"
                ? "Classic 3-Band Sefer Folio"
                : "צורת הדף המבואר (ג׳ מדורים)"}
            </button>
          </div>
        )}

        {readingLens >= 1 && !isKinyan && (
          <BiurimSection maamar={m} uiLang={uiLang} />
        )}

        {(readingLens >= 2 || isKinyan) && (
          <HearotSection
            numberedCits={numberedCits}
            notePointers={notePointers}
            uiLang={uiLang}
            buildCitHref={buildCitHref}
          />
        )}

        {readingLens >= 3 && (
          <>
            <IyunimSection
              maamar={m}
              tier1Pars={tier1Pars}
              triad={triad}
              tocById={tocById}
              uiLang={uiLang}
              actions={actions}
            />

            <SugyaDossiersAndBlueprintSection
              maamar={m}
              compositeThreads={m.composite_threads ?? []}
              dossiersById={dossiersById}
              blueprintMatches={(blueprintMatchesQuery.data?.matches ?? []).filter(
                (bm) =>
                  bm.source_maamar_id === m.maamar_id ||
                  bm.target_maamar_id === m.maamar_id,
              )}
              uiLang={uiLang}
              actions={actions}
            />

            <RelatedThemesSection
              memberThemes={memberThemes}
              uiLang={uiLang}
              actions={actions}
            />

            <BacklinksFooter
              currentMaamarTitleHe={m.title.header_he}
              items={backlinks}
              tocById={tocById}
              uiLang={uiLang}
            />
          </>
        )}

        <MaamarFooterNav
          prevM={prevM}
          nextM={nextM}
          uiLang={uiLang}
          actions={actions}
        />

        <CitationSlip />
      </>
    );
  };

  return (
    <main className={pinnedPanes.length > 0 ? "reader-stage has-desk" : "reader-stage"}>
      <div
        id="reading-progress-bar"
        className="reading-progress-bar no-print"
        aria-hidden="true"
      >
        <div
          id="reading-progress-fill"
          className="reading-progress-fill"
          style={{ width: "0%" }}
        />
      </div>

      <GraphTrailBar />
      <StudyControlsBar />
      <MiniOutline />

      <div className={pinnedPanes.length > 0 ? "reader-with-desk" : undefined}>
        {/* Delegated event handlers route pointer/keyboard events to interactive inline links inside the sheet. */}
        {/* eslint-disable-next-line jsx-a11y-x/no-noninteractive-element-interactions */}
        <article
          id="sefer-sheet"
          className={`sefer-sheet${classicFolioMode ? " is-classic-folio" : ""}`}
          data-classic-folio={classicFolioMode ? "1" : undefined}
          ref={sheetRef}
          onPointerOver={handlePointerOver}
          onPointerOut={handlePointerOut}
          onFocus={handleFocus}
          onBlur={handleBlur}
          onClick={handleClick}
          onKeyDown={handleKeyDown}
        >
          {renderSheetBody()}
        </article>
        <SlidingPaneStack />
      </div>

      <InlinePopover />
      <WordLookupPopover
        generateWordCandidates={generateWordLookupCandidates}
        fetchLiveSefariaWords={queryLiveSefariaWords}
      />
      <SelectionToolbar />
    </main>
  );
});
