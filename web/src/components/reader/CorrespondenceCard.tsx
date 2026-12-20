import { memo, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";
import { ChevronEndIcon, CorrespondenceIcon, VerificationSeal } from "../common/Icons.tsx";

export type CorrespondenceKind = "halacha_chassidus" | "mashal_nimshal";

export interface CorrespondencePairView {
  readonly id: string;
  readonly sourceHe: string;
  readonly targetHe: string;
  readonly segIndex: number;
  readonly anchorTextHe?: string;
}

export interface CorrespondenceGroupView {
  readonly id: string;
  readonly kind: CorrespondenceKind;
  readonly titleHe: string;
  readonly provenance: "verified" | "structural";
  readonly pairs: readonly CorrespondencePairView[];
}

export interface CorrespondenceCardProps {
  readonly groups: readonly CorrespondenceGroupView[];
  readonly uiLang: UiLang;
  readonly onPulseSegment?: (segIndex: number, anchorTextHe?: string) => void;
}

const ROW_UNIT_HEIGHT = 76;
const SVG_WIDTH = 72;

export const CorrespondenceCard = memo(function CorrespondenceCard({
  groups,
  uiLang,
  onPulseSegment,
}: CorrespondenceCardProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const [expanded, setExpanded] = useState(true);
  const [selectedGroupIdx, setSelectedGroupIdx] = useState(0);
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const [activeIdx, setActiveIdx] = useState<number | null>(null);
  const pulseTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (pulseTimerRef.current !== null) {
        clearTimeout(pulseTimerRef.current);
        pulseTimerRef.current = null;
      }
    };
  }, []);

  const safeGroupIdx = selectedGroupIdx < groups.length ? selectedGroupIdx : 0;
  const activeGroup = groups[safeGroupIdx];

  const handleSelectPair = useCallback(
    (pair: CorrespondencePairView, idx: number): void => {
      setActiveIdx(idx);
      if (onPulseSegment !== undefined) {
        onPulseSegment(pair.segIndex, pair.anchorTextHe);
        return;
      }
      const segEl = document.getElementById(`seg-${String(pair.segIndex)}`);
      if (segEl === null) return;
      if (pulseTimerRef.current !== null) {
        clearTimeout(pulseTimerRef.current);
        pulseTimerRef.current = null;
      }
      document.querySelectorAll(".correspondence-seg-pulse").forEach((el) => {
        el.classList.remove("correspondence-seg-pulse");
      });
      segEl.classList.add("correspondence-seg-pulse");
      const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      segEl.scrollIntoView({
        behavior: prefersReduced ? "auto" : "smooth",
        block: "center",
      });
      pulseTimerRef.current = setTimeout(() => {
        pulseTimerRef.current = null;
        segEl.classList.remove("correspondence-seg-pulse");
      }, 2200);
    },
    [onPulseSegment],
  );

  if (groups.length === 0 || activeGroup === undefined || activeGroup.pairs.length === 0) {
    return null;
  }

  const isHalacha = activeGroup.kind === "halacha_chassidus";
  const rightColHeader = isHalacha
    ? dict.corrHalachaColumn
    : dict.corrMashalColumn;
  const leftColHeader = isHalacha
    ? dict.corrChassidusColumn
    : dict.corrNimshalColumn;
  const kindBadge = isHalacha
    ? dict.corrKindHalacha
    : dict.corrKindMashal;
  const provenanceLabel =
    activeGroup.provenance === "verified"
      ? dict.corrProvenanceVerified
      : dict.corrProvenanceStructural;

  const pairCount = activeGroup.pairs.length;
  const svgHeight = Math.max(ROW_UNIT_HEIGHT, pairCount * ROW_UNIT_HEIGHT);
  const highlightedIdx = hoveredIdx ?? activeIdx;

  return (
    <section
      className="correspondence-card no-print"
      aria-label={dict.corrSectionAria}
      data-correspondence-card="1"
      data-correspondence-kind={activeGroup.kind}
      dir={dir}
    >
      <div className="correspondence-header" dir={dir}>
        <button
          type="button"
          className="correspondence-toggle-btn"
          aria-expanded={expanded}
          onClick={() => {
            setExpanded((prev) => !prev);
          }}
        >
          <ChevronEndIcon
            size={14}
            className={`correspondence-chevron${expanded ? " is-open" : ""}`}
          />
          <CorrespondenceIcon size={15} />
          <span className="correspondence-kind-pill">{kindBadge}</span>
          <strong className="correspondence-title" dir="rtl">
            {activeGroup.titleHe}
          </strong>
        </button>

        <div className="correspondence-meta" dir={dir}>
          <span
            className={`correspondence-prov-pill${activeGroup.provenance === "verified" ? " is-verified" : " is-structural"}`}
          >
            <VerificationSeal
              status={activeGroup.provenance === "verified" ? "blind" : "unconfirmed"}
              size={11}
            />
            <span>{provenanceLabel}</span>
          </span>
        </div>
      </div>

      {expanded && (
        <div className="correspondence-body">
          {groups.length > 1 && (
            <div className="correspondence-group-tabs" role="tablist" dir={dir}>
              {groups.map((grp, idx) => (
                <button
                  key={grp.id}
                  type="button"
                  role="tab"
                  aria-selected={idx === safeGroupIdx}
                  className={`pill-filter${idx === safeGroupIdx ? " active" : ""}`}
                  onClick={() => {
                    setSelectedGroupIdx(idx);
                    setHoveredIdx(null);
                    setActiveIdx(null);
                  }}
                >
                  {grp.kind === "halacha_chassidus"
                    ? dict.corrKindHalacha
                    : dict.corrKindMashal}
                  {" · "}
                  <bdi dir="rtl">{grp.titleHe}</bdi>
                </button>
              ))}
            </div>
          )}

          <p className="correspondence-hint" dir={dir}>
            {dict.corrClickHint}
          </p>

          <div className="correspondence-col-headers" dir="rtl">
            <div className="correspondence-col-title">{rightColHeader}</div>
            <div className="correspondence-col-spacer" aria-hidden="true" />
            <div className="correspondence-col-title">{leftColHeader}</div>
          </div>

          <div className="correspondence-grid-wrap" dir="rtl">
            <div className="correspondence-col correspondence-col-source">
              {activeGroup.pairs.map((pair, idx) => {
                const isLit = highlightedIdx === idx;
                const segLbl =
                  uiLang === "en"
                    ? `Seg. ${String(pair.segIndex)}`
                    : `אות ${intToGematria(pair.segIndex)}`;
                return (
                  <button
                    key={`${pair.id}-src`}
                    type="button"
                    className={`correspondence-clause is-source${isLit ? " is-linked" : ""}`}
                    data-corr-pair={idx}
                    data-corr-side="source"
                    data-corr-seg={pair.segIndex}
                    onMouseEnter={() => {
                      setHoveredIdx(idx);
                    }}
                    onMouseLeave={() => {
                      setHoveredIdx(null);
                    }}
                    onFocus={() => {
                      setHoveredIdx(idx);
                    }}
                    onBlur={() => {
                      setHoveredIdx(null);
                    }}
                    onClick={() => {
                      handleSelectPair(pair, idx);
                    }}
                  >
                    <span className="correspondence-clause-num" dir="ltr">
                      {idx + 1}
                    </span>
                    <span className="correspondence-clause-text" dir="rtl">
                      {pair.sourceHe}
                    </span>
                    <span className="correspondence-seg-chip" dir={dir}>
                      {segLbl}
                    </span>
                  </button>
                );
              })}
            </div>

            <div className="correspondence-svg-gutter" aria-hidden="true">
              <svg
                className="correspondence-curves-svg"
                viewBox={`0 0 ${String(SVG_WIDTH)} ${String(svgHeight)}`}
                preserveAspectRatio="none"
              >
                {activeGroup.pairs.map((pair, idx) => {
                  const y = (idx + 0.5) * ROW_UNIT_HEIGHT;
                  const isLit = highlightedIdx === idx;
                  const isDimmed = highlightedIdx !== null && !isLit;
                  const curveBend = (idx % 2 === 0 ? -1 : 1) * 6;
                  const pathD = `M ${String(SVG_WIDTH - 2)} ${String(y)} C ${String(SVG_WIDTH * 0.65)} ${String(y + curveBend)}, ${String(SVG_WIDTH * 0.35)} ${String(y - curveBend)}, 2 ${String(y)}`;
                  return (
                    <g key={`${pair.id}-curve`}>
                      <path
                        d={pathD}
                        className={`correspondence-curve${isLit ? " is-linked" : ""}${isDimmed ? " is-dimmed" : ""}`}
                        fill="none"
                      />
                      <circle
                        cx={SVG_WIDTH - 3}
                        cy={y}
                        r={isLit ? 3.5 : 2.3}
                        className={`correspondence-dot${isLit ? " is-linked" : ""}`}
                      />
                      <circle
                        cx={3}
                        cy={y}
                        r={isLit ? 3.5 : 2.3}
                        className={`correspondence-dot${isLit ? " is-linked" : ""}`}
                      />
                    </g>
                  );
                })}
              </svg>
            </div>

            <div className="correspondence-col correspondence-col-target">
              {activeGroup.pairs.map((pair, idx) => {
                const isLit = highlightedIdx === idx;
                return (
                  <button
                    key={`${pair.id}-tgt`}
                    type="button"
                    className={`correspondence-clause is-target${isLit ? " is-linked" : ""}`}
                    data-corr-pair={idx}
                    data-corr-side="target"
                    data-corr-seg={pair.segIndex}
                    onMouseEnter={() => {
                      setHoveredIdx(idx);
                    }}
                    onMouseLeave={() => {
                      setHoveredIdx(null);
                    }}
                    onFocus={() => {
                      setHoveredIdx(idx);
                    }}
                    onBlur={() => {
                      setHoveredIdx(null);
                    }}
                    onClick={() => {
                      handleSelectPair(pair, idx);
                    }}
                  >
                    <span className="correspondence-clause-text" dir="rtl">
                      {pair.targetHe}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="correspondence-mobile-stack" dir="rtl">
            {activeGroup.pairs.map((pair, idx) => {
              const isLit = activeIdx === idx;
              const segLbl =
                uiLang === "en"
                  ? `Seg. ${String(pair.segIndex)}`
                  : `אות ${intToGematria(pair.segIndex)}`;
              return (
                <button
                  key={`${pair.id}-mob`}
                  type="button"
                  className={`correspondence-mobile-pair${isLit ? " is-linked" : ""}`}
                  data-corr-mobile-pair={idx}
                  data-corr-seg={pair.segIndex}
                  onClick={() => {
                    handleSelectPair(pair, idx);
                  }}
                >
                  <div className="correspondence-mobile-head" dir={dir}>
                    <span className="correspondence-col-title">{rightColHeader}</span>
                    <span className="correspondence-seg-chip">{segLbl}</span>
                  </div>
                  <div className="correspondence-mobile-clause" dir="rtl">
                    {pair.sourceHe}
                  </div>
                  <div className="correspondence-mobile-arrow" aria-hidden="true">
                    ↓
                  </div>
                  <div className="correspondence-col-title" dir={dir}>
                    {leftColHeader}
                  </div>
                  <div className="correspondence-mobile-clause is-target" dir="rtl">
                    {pair.targetHe}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
});
