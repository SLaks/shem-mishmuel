import { memo, useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";

export interface DiyukAlignedToken {
  readonly text: string;
  readonly kind: "shared" | "author_added" | "source_omitted";
  readonly partnerIndex: number | null;
}

export interface DiyukAlignmentView {
  readonly quoteTokens: readonly DiyukAlignedToken[];
  readonly sourceTokens: readonly DiyukAlignedToken[];
}

export interface DiyukWordDiffProps {
  readonly alignment: DiyukAlignmentView;
  readonly uiLang: UiLang;
  readonly girsaNoteHe?: string;
}

export const DiyukWordDiff = memo(function DiyukWordDiff({
  alignment,
  uiLang,
  girsaNoteHe,
}: DiyukWordDiffProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const [hoverSide, setHoverSide] = useState<"quote" | "source" | null>(null);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const activeQuoteToken =
    hoverSide === "quote" && hoverIdx !== null
      ? alignment.quoteTokens[hoverIdx]
      : undefined;
  const activeSourceToken =
    hoverSide === "source" && hoverIdx !== null
      ? alignment.sourceTokens[hoverIdx]
      : undefined;

  const isQuoteHighlighted = (idx: number): boolean => {
    if (hoverSide === "quote" && hoverIdx === idx) return true;
    if (hoverSide === "source" && activeSourceToken?.partnerIndex === idx) return true;
    return false;
  };

  const isSourceHighlighted = (idx: number): boolean => {
    if (hoverSide === "source" && hoverIdx === idx) return true;
    if (hoverSide === "quote" && activeQuoteToken?.partnerIndex === idx) return true;
    return false;
  };

  return (
    <div className="diyuk-diff-panel" dir={dir} data-diyuk-diff="1">
      <div className="diyuk-diff-head" dir={dir}>
        <span className="diyuk-diff-title">{dict.diyukDiffHeading}</span>
        <div className="diyuk-diff-legend" dir={dir}>
          <span className="diyuk-legend-chip is-shared">{dict.diyukDiffLegendShared}</span>
          <span className="diyuk-legend-chip is-added">{dict.diyukDiffLegendAdded}</span>
          <span className="diyuk-legend-chip is-omitted">{dict.diyukDiffLegendOmitted}</span>
        </div>
      </div>

      <div className="diyuk-diff-columns">
        <div className="diyuk-diff-col" dir="rtl">
          <div className="diyuk-diff-col-label" dir={dir}>
            {dict.diyukDiffSmSide}
          </div>
          <div className="diyuk-token-stream" dir="rtl">
            {alignment.quoteTokens.map((tok, idx) => {
              const linked = isQuoteHighlighted(idx);
              return (
                <span
                  key={`q-${String(idx)}-${tok.text}`}
                  className={`diyuk-tok diyuk-tok-${tok.kind}${linked ? " is-tethered" : ""}`}
                  data-diyuk-side="quote"
                  data-diyuk-idx={idx}
                  data-diyuk-partner={tok.partnerIndex ?? undefined}
                  onPointerEnter={() => {
                    setHoverSide("quote");
                    setHoverIdx(idx);
                  }}
                  onPointerLeave={() => {
                    setHoverSide(null);
                    setHoverIdx(null);
                  }}
                >
                  {tok.text}
                </span>
              );
            }).flatMap((node, i) => (i === 0 ? [node] : [" ", node]))}
          </div>
        </div>

        <div className="diyuk-diff-col" dir="rtl">
          <div className="diyuk-diff-col-label" dir={dir}>
            {dict.diyukDiffSourceSide}
          </div>
          <div className="diyuk-token-stream" dir="rtl">
            {alignment.sourceTokens.map((tok, idx) => {
              const linked = isSourceHighlighted(idx);
              return (
                <span
                  key={`s-${String(idx)}-${tok.text}`}
                  className={`diyuk-tok diyuk-tok-${tok.kind}${linked ? " is-tethered" : ""}`}
                  data-diyuk-side="source"
                  data-diyuk-idx={idx}
                  data-diyuk-partner={tok.partnerIndex ?? undefined}
                  onPointerEnter={() => {
                    setHoverSide("source");
                    setHoverIdx(idx);
                  }}
                  onPointerLeave={() => {
                    setHoverSide(null);
                    setHoverIdx(null);
                  }}
                >
                  {tok.text}
                </span>
              );
            }).flatMap((node, i) => (i === 0 ? [node] : [" ", node]))}
          </div>
        </div>
      </div>

      {girsaNoteHe !== undefined && girsaNoteHe !== "" && (
        <div className="diyuk-girsa-note" dir="rtl">
          <strong>{dict.girsaNotePrefix}</strong> {girsaNoteHe}
        </div>
      )}
    </div>
  );
});
