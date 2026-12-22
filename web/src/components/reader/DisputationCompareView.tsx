import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings, openExternalSourceLabelUi } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { DisputationIcon, ExternalLinkIcon } from "../common/Icons.tsx";

export type ExpounderStanceKind =
  | "agrees"
  | "expands"
  | "disagrees"
  | "parallel_reading";

export interface DisputationSideView {
  readonly headingHe: string;
  readonly headingEn: string;
  readonly sourceLabelHe: string;
  readonly excerptHe: string;
  readonly summaryHe?: string;
  readonly supercommentaryTagHe?: string;
  readonly externalUrl?: string;
}

export interface DisputationCompareViewProps {
  readonly uiLang: UiLang;
  readonly shemMiShmuelSide: DisputationSideView;
  readonly contrastingSide: DisputationSideView;
  readonly disputedPhraseHe?: string;
  readonly stanceNoteHe?: string;
  readonly compact?: boolean;
}

export const DisputationCompareView = memo(function DisputationCompareView({
  uiLang,
  shemMiShmuelSide,
  contrastingSide,
  disputedPhraseHe,
  stanceNoteHe,
  compact = false,
}: DisputationCompareViewProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const contrastUrl = safeHttpUrl(contrastingSide.externalUrl);

  return (
    <div
      className={`disputation-compare-box${compact ? " is-compact" : ""}`}
      data-disputation-view="1"
      dir={dir}
    >
      <div className="disputation-compare-head" dir={dir}>
        <span className="disputation-compare-title">
          <DisputationIcon size={14} />
          <span>{dict.disputationViewTitle}</span>
        </span>
        {disputedPhraseHe !== undefined && disputedPhraseHe !== "" && (
          <span className="disputation-pivot-chip" dir="rtl">
            {dict.disputedPhrasePrefix} ”{disputedPhraseHe}“
          </span>
        )}
      </div>

      <div className="disputation-columns" dir="rtl">
        <div className="disputation-col is-sm" data-disputation-col="sm">
          <div className="disputation-col-header" dir={dir}>
            <span className="disputation-col-badge is-sm">
              {uiLang === "en" ? shemMiShmuelSide.headingEn : shemMiShmuelSide.headingHe}
            </span>
            <span className="disputation-col-source" dir="rtl">
              {shemMiShmuelSide.sourceLabelHe}
            </span>
          </div>
          {shemMiShmuelSide.excerptHe !== "" && (
            <blockquote className="disputation-excerpt" dir="rtl">
              ”{shemMiShmuelSide.excerptHe}“
            </blockquote>
          )}
          {shemMiShmuelSide.summaryHe !== undefined &&
            shemMiShmuelSide.summaryHe !== "" && (
              <p className="disputation-summary" dir="rtl">
                {shemMiShmuelSide.summaryHe}
              </p>
            )}
        </div>

        <div className="disputation-col is-contrast" data-disputation-col="contrast">
          <div className="disputation-col-header" dir={dir}>
            <span className="disputation-col-badge is-contrast">
              {uiLang === "en" ? contrastingSide.headingEn : contrastingSide.headingHe}
            </span>
            <span className="disputation-col-source" dir="rtl">
              {contrastingSide.sourceLabelHe}
            </span>
            {contrastingSide.supercommentaryTagHe !== undefined &&
              contrastingSide.supercommentaryTagHe !== "" && (
                <span className="supercommentary-chip" dir="rtl">
                  {contrastingSide.supercommentaryTagHe}
                </span>
              )}
          </div>
          {contrastingSide.excerptHe !== "" && (
            <blockquote className="disputation-excerpt" dir="rtl">
              ”{contrastingSide.excerptHe}“
            </blockquote>
          )}
          {contrastingSide.summaryHe !== undefined &&
            contrastingSide.summaryHe !== "" && (
              <p className="disputation-summary" dir="rtl">
                {contrastingSide.summaryHe}
              </p>
            )}
          {contrastUrl !== "" && (
            <div className="disputation-ext-row" dir={dir}>
              <a
                className="ext-link"
                href={contrastUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                {openExternalSourceLabelUi(uiLang, undefined, contrastUrl, false)} <ExternalLinkIcon size={12} />
              </a>
            </div>
          )}
        </div>
      </div>

      {stanceNoteHe !== undefined && stanceNoteHe !== "" && (
        <div className="disputation-note" dir="rtl">
          {stanceNoteHe}
        </div>
      )}
    </div>
  );
});
