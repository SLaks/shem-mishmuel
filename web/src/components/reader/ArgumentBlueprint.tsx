import { memo, useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import {
  scrollBlueprintMoveIntoView,
  type BlueprintMoveSpec,
} from "../../reader/blueprintDomMapper.ts";
import {
  setActiveBlueprintStep,
  setHoveredBlueprintStep,
  toggleBlueprintSpineSkim,
  useBlueprintUiState,
} from "../../reader/blueprintStore.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { BlueprintStageKind, Maamar, UiLang } from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";

export type { BlueprintStageKind };

export interface BlueprintStageNode {
  readonly id: string;
  readonly stepId?: string;
  readonly moveIndex?: number;
  readonly subLabelHe?: string;
  readonly stage: BlueprintStageKind;
  readonly segIndex: number;
  readonly summaryHe: string;
  readonly snippetHe?: string;
  readonly resolvesStepId?: string;
  readonly moveSpec?: BlueprintMoveSpec;
  readonly kushyaId?: string;
  readonly targetSegs?: readonly number[];
  readonly linkedParallelCount?: number;
  readonly linkedCitationCount?: number;
  readonly sugyaDossierCount?: number;
}

export interface ArgumentBlueprintProps {
  readonly maamar: Maamar;
  readonly nodes: readonly BlueprintStageNode[];
  readonly uiLang: UiLang;
  readonly isKinyan: boolean;
  readonly kinyanRevealed: ReadonlySet<string>;
  readonly highlightedKushyaId: string | null;
  readonly currentSegIndex: number | null;
  readonly onJumpSeg: (segIndex: number, kushyaId?: string | null) => void;
}

function updateUrlHashQuietly(stepId: string): void {
  if (typeof window === "undefined") return;
  const nextUrl = `${window.location.pathname}${window.location.search}#${stepId}`;
  window.history.replaceState(window.history.state, "", nextUrl);
}

function isSegmentOffscreen(segIndex: number): boolean {
  if (typeof document === "undefined" || typeof window === "undefined") {
    return false;
  }
  const el = document.getElementById(`seg-${String(segIndex)}`);
  if (!el) return false;
  const rect = el.getBoundingClientRect();
  return rect.bottom < 48 || rect.top > window.innerHeight - 48;
}

export const ArgumentBlueprint = memo(function ArgumentBlueprint({
  maamar,
  nodes,
  uiLang,
  isKinyan,
  kinyanRevealed,
  highlightedKushyaId,
  currentSegIndex,
  onJumpSeg,
}: ArgumentBlueprintProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();
  const bpState = useBlueprintUiState();
  const [offscreenPreview, setOffscreenPreview] = useState<{
    readonly stepId: string;
    readonly label: string;
    readonly snippetHe: string;
  } | null>(null);

  const stageLabel = (kind: BlueprintStageKind): string => {
    switch (kind) {
      case "opening":
        return dict.blueprintStageOpening;
      case "kushya":
        return dict.blueprintStageKushya;
      case "mashal":
        return dict.blueprintStageMashal;
      case "yesod":
        return dict.blueprintStageYesod;
      case "tirutz":
        return dict.blueprintStageTirutz;
      case "avodah":
        return dict.blueprintStageAvodah;
    }
  };

  if (nodes.length === 0) return null;

  const kushyos = maamar.mavo?.kushyos ?? [];

  // Active move index for reverse scroll-spy & docked mobile Argument Stepper pill
  const resolvedActiveIdx = (() => {
    if (bpState.activeStepId !== null) {
      const idx = nodes.findIndex(
        (n) => (n.stepId ?? n.id) === bpState.activeStepId,
      );
      if (idx >= 0) return idx;
    }
    if (currentSegIndex !== null) {
      const segIdx = nodes.findIndex((n) => n.segIndex === currentSegIndex);
      if (segIdx >= 0) return segIdx;
    }
    return 0;
  })();

  const currentStepperNode = nodes[resolvedActiveIdx] ?? nodes[0];

  const activateNode = (node: BlueprintStageNode): void => {
    const isResolutionStage = node.stage === "yesod" || node.stage === "tirutz";
    const isVeiled =
      isKinyan &&
      isResolutionStage &&
      !kinyanRevealed.has("mavo") &&
      !kinyanRevealed.has(`seg-${String(node.segIndex)}`);
    if (isVeiled) {
      actions.revealKinyanKey?.(`seg-${String(node.segIndex)}`);
      return;
    }
    const stepId = node.stepId ?? node.id;
    setActiveBlueprintStep(stepId);
    if (/^p[1-9]\d*-m[1-9]\d*$/.test(stepId)) {
      updateUrlHashQuietly(stepId);
    }
    if (node.moveSpec !== undefined && typeof document !== "undefined") {
      if (scrollBlueprintMoveIntoView(document, node.moveSpec)) {
        return;
      }
    }
    const nextKushya =
      node.kushyaId !== undefined && node.kushyaId !== ""
        ? node.kushyaId === highlightedKushyaId
          ? null
          : node.kushyaId
        : undefined;
    onJumpSeg(node.segIndex, nextKushya);
  };

  return (
    <section
      className="argument-blueprint no-print"
      aria-label={dict.blueprintAria}
      dir={dir}
    >
      <div className="blueprint-toolbar" dir={dir}>
        <span className="blueprint-toolbar-title">{dict.blueprintAria}</span>
        <button
          type="button"
          className={`mini-pill blueprint-skim-toggle${bpState.spineSkimActive ? " active" : ""}`}
          data-blueprint-spine-skim="1"
          aria-pressed={bpState.spineSkimActive}
          title={dict.blueprintSpineSkimTitle}
          onClick={() => {
            toggleBlueprintSpineSkim();
          }}
        >
          {dict.blueprintSpineSkimBtn}
        </button>
      </div>

      <div className="blueprint-flow-grid" dir={dir}>
        {nodes.map((node, idx) => {
          const stepId = node.stepId ?? node.id;
          const isResolutionStage =
            node.stage === "yesod" || node.stage === "tirutz";
          const isVeiled =
            isKinyan &&
            isResolutionStage &&
            !kinyanRevealed.has("mavo") &&
            !kinyanRevealed.has(`seg-${String(node.segIndex)}`);
          const isActiveKushya =
            node.kushyaId !== undefined &&
            node.kushyaId !== "" &&
            node.kushyaId === highlightedKushyaId;
          const isFocusedStep =
            bpState.activeStepId === stepId || bpState.hoveredStepId === stepId;
          const isActiveSeg =
            bpState.activeStepId === null && currentSegIndex === node.segIndex;
          const subLbl =
            node.subLabelHe !== undefined && node.subLabelHe !== ""
              ? node.subLabelHe
              : intToGematria(node.segIndex);
          const segLbl =
            uiLang === "en"
              ? `Seg. ${String(node.segIndex)}${node.moveIndex !== undefined && node.moveIndex > 1 ? `.${String(node.moveIndex)}` : ""}`
              : `אות ${subLbl}`;

          const handleHoverEnter = (): void => {
            setHoveredBlueprintStep(stepId);
            if (!isVeiled && isSegmentOffscreen(node.segIndex)) {
              setOffscreenPreview({
                stepId,
                label: `${stageLabel(node.stage)} (${segLbl})`,
                snippetHe: node.snippetHe ?? node.summaryHe,
              });
            } else {
              setOffscreenPreview(null);
            }
          };

          const handleHoverLeave = (): void => {
            setHoveredBlueprintStep(null);
            setOffscreenPreview((prev) =>
              prev?.stepId === stepId ? null : prev,
            );
          };

          return (
            <div key={stepId} className="blueprint-step-cell">
              {idx > 0 && (
                <svg
                  className="blueprint-connector icon-directional"
                  width="22"
                  height="16"
                  viewBox="0 0 22 16"
                  aria-hidden="true"
                >
                  <line
                    x1="2"
                    y1="8"
                    x2="17"
                    y2="8"
                    stroke="currentColor"
                    strokeWidth="1.5"
                  />
                  <polyline
                    points="13,4 18,8 13,12"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                  />
                </svg>
              )}

              <button
                type="button"
                className={`blueprint-node stage-${node.stage}${isFocusedStep || isActiveSeg || isActiveKushya ? " is-active" : ""}${isVeiled ? " is-veiled" : ""}`}
                data-blueprint-stage={node.stage}
                data-blueprint-seg={node.segIndex}
                data-blueprint-step={stepId}
                onMouseEnter={handleHoverEnter}
                onMouseLeave={handleHoverLeave}
                onFocus={handleHoverEnter}
                onBlur={handleHoverLeave}
                onClick={() => {
                  activateNode(node);
                }}
              >
                <div className="blueprint-node-head" dir={dir}>
                  <span className="blueprint-stage-tag">
                    {stageLabel(node.stage)}
                  </span>
                  <span className="blueprint-seg-ref">{segLbl}</span>
                </div>
                <div
                  className="blueprint-node-body"
                  dir={isVeiled ? dir : "rtl"}
                >
                  {isVeiled ? dict.blueprintVeiledLabel : node.summaryHe}
                </div>
                {!isVeiled &&
                  ((node.linkedParallelCount ?? 0) > 0 ||
                    (node.sugyaDossierCount ?? 0) > 0) && (
                    <div className="blueprint-move-tethers" dir={dir}>
                      {(node.linkedParallelCount ?? 0) > 0 && (
                        <span className="blueprint-tether-chip">
                          {uiLang === "en"
                            ? `${String(node.linkedParallelCount)} par.`
                            : `${String(node.linkedParallelCount)} מקב׳`}
                        </span>
                      )}
                      {(node.sugyaDossierCount ?? 0) > 0 && (
                        <span className="blueprint-tether-chip is-dossier">
                          {uiLang === "en"
                            ? `${String(node.sugyaDossierCount)} sugya`
                            : `${String(node.sugyaDossierCount)} סוגיא`}
                        </span>
                      )}
                    </div>
                  )}
              </button>
            </div>
          );
        })}
      </div>

      {offscreenPreview !== null && (
        <div
          className="blueprint-preview-banner"
          data-blueprint-preview="1"
          dir={dir}
        >
          <span className="blueprint-preview-label">
            {dict.blueprintOffscreenPreviewLabel} {offscreenPreview.label}
          </span>
          <span className="blueprint-preview-snippet" dir="rtl">
            “{offscreenPreview.snippetHe}”
          </span>
        </div>
      )}

      {kushyos.length > 0 && (
        <div className="blueprint-tether-strip" dir={dir}>
          {kushyos.map((k) => {
            const active = k.kushya_id === highlightedKushyaId;
            const fromLbl =
              uiLang === "en"
                ? String(k.raised_in_seg)
                : intToGematria(k.raised_in_seg);
            const toLbl = k.resolved_in_segs
              .map((n) => (uiLang === "en" ? String(n) : intToGematria(n)))
              .join(", ");
            return (
              <button
                key={k.kushya_id}
                type="button"
                className={`blueprint-tether-pill${active ? " active" : ""}`}
                aria-pressed={active}
                dir={dir}
                onClick={() => {
                  const targetSeg = active
                    ? k.raised_in_seg
                    : (k.resolved_in_segs[0] ?? k.raised_in_seg);
                  onJumpSeg(targetSeg, active ? null : k.kushya_id);
                }}
              >
                <span className="tether-kushya-lbl" dir="rtl">
                  {k.label_he}
                </span>
                <svg
                  className="tether-arc-svg icon-directional"
                  width="28"
                  height="12"
                  viewBox="0 0 28 12"
                  aria-hidden="true"
                >
                  <path
                    d="M2 10 Q14 1 25 10"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.4"
                  />
                  <polyline
                    points="21,7 25.5,10 21.5,11.5"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.4"
                  />
                </svg>
                <span dir={dir}>
                  {fromLbl} {uiLang === "en" ? "→" : "←"} {toLbl}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {currentStepperNode !== undefined && (
        <div
          className="blueprint-mobile-stepper no-print"
          data-blueprint-stepper="1"
          dir={dir}
        >
          <button
            type="button"
            className="blueprint-stepper-nav"
            data-blueprint-stepper-prev="1"
            disabled={resolvedActiveIdx <= 0}
            aria-label={dict.blueprintPrevMove}
            title={dict.blueprintPrevMove}
            onClick={() => {
              const prevNode = nodes[resolvedActiveIdx - 1];
              if (prevNode !== undefined) activateNode(prevNode);
            }}
          >
            {uiLang === "en" ? "◀" : "▶"}
          </button>
          <button
            type="button"
            className="blueprint-stepper-center"
            data-blueprint-stepper-current={
              currentStepperNode.stepId ?? currentStepperNode.id
            }
            onClick={() => {
              activateNode(currentStepperNode);
            }}
          >
            <span className="blueprint-stepper-badge">
              {currentStepperNode.subLabelHe ??
                intToGematria(currentStepperNode.segIndex)}
            </span>
            <span className="blueprint-stepper-stage">
              {stageLabel(currentStepperNode.stage)}
            </span>
            <span className="blueprint-stepper-summary" dir="rtl">
              {currentStepperNode.summaryHe}
            </span>
          </button>
          <button
            type="button"
            className="blueprint-stepper-nav"
            data-blueprint-stepper-next="1"
            disabled={resolvedActiveIdx >= nodes.length - 1}
            aria-label={dict.blueprintNextMove}
            title={dict.blueprintNextMove}
            onClick={() => {
              const nextNode = nodes[resolvedActiveIdx + 1];
              if (nextNode !== undefined) activateNode(nextNode);
            }}
          >
            {uiLang === "en" ? "▶" : "◀"}
          </button>
        </div>
      )}
    </section>
  );
});
