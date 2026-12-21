import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { Maamar, UiLang } from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";

export type BlueprintStageKind =
  | "opening"
  | "kushya"
  | "mashal"
  | "yesod"
  | "tirutz"
  | "avodah";

export interface BlueprintStageNode {
  readonly id: string;
  readonly stage: BlueprintStageKind;
  readonly segIndex: number;
  readonly summaryHe: string;
  readonly kushyaId?: string;
  readonly targetSegs?: readonly number[];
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

  return (
    <section
      className="argument-blueprint no-print"
      aria-label={dict.blueprintAria}
      dir={dir}
    >
      <div className="blueprint-flow-grid" dir={dir}>
        {nodes.map((node, idx) => {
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
          const isActiveSeg = currentSegIndex === node.segIndex;
          const segLbl =
            uiLang === "en"
              ? `Seg. ${String(node.segIndex)}`
              : `אות ${intToGematria(node.segIndex)}`;

          return (
            <div key={node.id} className="blueprint-step-cell">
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
                className={`blueprint-node stage-${node.stage}${isActiveSeg || isActiveKushya ? " is-active" : ""}${isVeiled ? " is-veiled" : ""}`}
                data-blueprint-stage={node.stage}
                data-blueprint-seg={node.segIndex}
                onClick={() => {
                  if (isVeiled) {
                    actions.revealKinyanKey?.(`seg-${String(node.segIndex)}`);
                    return;
                  }
                  const nextKushya =
                    node.kushyaId !== undefined && node.kushyaId !== ""
                      ? node.kushyaId === highlightedKushyaId
                        ? null
                        : node.kushyaId
                      : undefined;
                  onJumpSeg(node.segIndex, nextKushya);
                }}
              >
                <div className="blueprint-node-head" dir={dir}>
                  <span className="blueprint-stage-tag">{stageLabel(node.stage)}</span>
                  <span className="blueprint-seg-ref">{segLbl}</span>
                </div>
                <div className="blueprint-node-body" dir={isVeiled ? dir : "rtl"}>
                  {isVeiled ? dict.blueprintVeiledLabel : node.summaryHe}
                </div>
              </button>
            </div>
          );
        })}
      </div>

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
    </section>
  );
});
