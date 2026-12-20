import { memo, useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";
import { VerificationSeal } from "../common/Icons.tsx";

export type GirsaVariantKindUi =
  | "intentional_reframe"
  | "alternative_girsa"
  | "memory_paraphrase"
  | "exact_match";

export type GirsaProvenanceUi = "blind_verified" | "deterministic_heuristic";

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
  readonly girsaVariantKind?: GirsaVariantKindUi;
  readonly girsaProvenance?: GirsaProvenanceUi;
  readonly girsaReasonHe?: string;
}

type DisplayDiyukTokenKind = DiyukAlignedToken["kind"] | "source_context";

interface DisplayDiyukToken {
  readonly text: string;
  readonly kind: DisplayDiyukTokenKind;
  readonly partnerIndex: number | null;
}

export const DiyukWordDiff = memo(function DiyukWordDiff({
  alignment,
  uiLang,
  girsaNoteHe,
  girsaVariantKind,
  girsaProvenance,
  girsaReasonHe,
}: DiyukWordDiffProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const [hoverSide, setHoverSide] = useState<"quote" | "source" | null>(null);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const girsaKindLabel =
    girsaVariantKind === "intentional_reframe"
      ? dict.girsaKindIntentional
      : girsaVariantKind === "alternative_girsa"
        ? dict.girsaKindAlternative
        : girsaVariantKind === "memory_paraphrase"
          ? dict.girsaKindMemory
          : girsaVariantKind === "exact_match"
            ? dict.girsaKindExact
            : "";
  const girsaProvLabel =
    girsaProvenance === "blind_verified"
      ? dict.girsaProvBlind
      : girsaProvenance === "deterministic_heuristic"
        ? dict.girsaProvHeuristic
        : "";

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

  let firstSharedSourceIdx = -1;
  let lastSharedSourceIdx = -1;
  for (let i = 0; i < alignment.sourceTokens.length; i++) {
    if (alignment.sourceTokens[i]?.kind === "shared") {
      if (firstSharedSourceIdx < 0) firstSharedSourceIdx = i;
      lastSharedSourceIdx = i;
    }
  }
  const displaySourceTokens: readonly DisplayDiyukToken[] =
    firstSharedSourceIdx < 0
      ? alignment.sourceTokens
      : alignment.sourceTokens.map((tok, idx) =>
          tok.kind === "source_omitted" &&
          (idx < firstSharedSourceIdx || idx > lastSharedSourceIdx)
            ? { ...tok, kind: "source_context" }
            : tok,
        );

  const renderTokenStream = (
    tokens: readonly DisplayDiyukToken[],
    side: "quote" | "source",
    isHighlighted: (idx: number) => boolean,
  ): ReactNode[] => {
    const out: ReactNode[] = [];
    let i = 0;
    while (i < tokens.length) {
      const tok = tokens[i];
      if (tok === undefined) {
        i++;
        continue;
      }
      if (out.length > 0) {
        out.push(" ");
      }
      if (tok.kind === "shared") {
        const idx = i;
        const linked = isHighlighted(idx);
        out.push(
          <span
            key={`${side}-${String(idx)}-${tok.text}`}
            className={`diyuk-tok diyuk-tok-shared${linked ? " is-tethered" : ""}`}
            data-diyuk-side={side}
            data-diyuk-idx={idx}
            data-diyuk-partner={tok.partnerIndex ?? undefined}
            onPointerEnter={() => {
              setHoverSide(side);
              setHoverIdx(idx);
            }}
            onPointerLeave={() => {
              setHoverSide(null);
              setHoverIdx(null);
            }}
          >
            {tok.text}
          </span>,
        );
        i++;
        continue;
      }

      const runKind = tok.kind;
      const runStart = i;
      const runNodes: ReactNode[] = [];
      while (i < tokens.length && tokens[i]?.kind === runKind) {
        const rTok = tokens[i];
        if (rTok === undefined) {
          i++;
          continue;
        }
        const idx = i;
        const linked = isHighlighted(idx);
        if (runNodes.length > 0) {
          runNodes.push(" ");
        }
        runNodes.push(
          <span
            key={`${side}-${String(idx)}-${rTok.text}`}
            className={`diyuk-tok diyuk-tok-${runKind}${linked ? " is-tethered" : ""}`}
            data-diyuk-side={side}
            data-diyuk-idx={idx}
            data-diyuk-partner={rTok.partnerIndex ?? undefined}
            onPointerEnter={() => {
              setHoverSide(side);
              setHoverIdx(idx);
            }}
            onPointerLeave={() => {
              setHoverSide(null);
              setHoverIdx(null);
            }}
          >
            {rTok.text}
          </span>,
        );
        i++;
      }
      out.push(
        <span
          key={`${side}-run-${runKind}-${String(runStart)}`}
          className={`diyuk-run diyuk-run-${runKind}`}
        >
          {runNodes}
        </span>,
      );
    }
    return out;
  };

  return (
    <div className="diyuk-diff-panel" dir={dir} data-diyuk-diff="1">
      <div className="diyuk-diff-head" dir={dir}>
        <div className="diyuk-diff-title-row" dir={dir}>
          <span className="diyuk-diff-title">{dict.diyukDiffHeading}</span>
          {girsaKindLabel !== "" && (
            <span
              className={`girsa-variant-badge is-${girsaVariantKind ?? "exact_match"}`}
              data-girsa-kind={girsaVariantKind}
              data-girsa-provenance={girsaProvenance}
              title={girsaReasonHe ?? girsaKindLabel}
              dir={dir}
            >
              <span>{girsaKindLabel}</span>
              {girsaProvLabel !== "" && (
                <span
                  className={`girsa-prov-tag${girsaProvenance === "blind_verified" ? " is-verified" : " is-heuristic"}`}
                >
                  <VerificationSeal
                    status={girsaProvenance === "blind_verified" ? "blind" : "unconfirmed"}
                    size={10}
                  />
                  <span>{girsaProvLabel}</span>
                </span>
              )}
            </span>
          )}
        </div>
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
            {renderTokenStream(alignment.quoteTokens, "quote", isQuoteHighlighted)}
          </div>
        </div>

        <div className="diyuk-diff-col" dir="rtl">
          <div className="diyuk-diff-col-label" dir={dir}>
            {dict.diyukDiffSourceSide}
          </div>
          <div className="diyuk-token-stream" dir="rtl">
            {renderTokenStream(displaySourceTokens, "source", isSourceHighlighted)}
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
