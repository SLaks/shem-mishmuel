import { memo, useMemo, type CSSProperties, type ReactNode } from "react";
import { serializeRevealedSet } from "../../../router.ts";
import { isMaamarLearned } from "../../../study-store.ts";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import {
  buildMaamarBlueprintNodes,
  computeSegmentHeatMap,
} from "../../reader/engineAdapters.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { intToGematria } from "../../utils/format.ts";
import { BlueprintIcon, CheckIcon } from "../common/Icons.tsx";
import { ArgumentBlueprint } from "./ArgumentBlueprint.tsx";

export const MiniOutline = memo(function MiniOutline(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const activeView = useAppSelector((s) => s.activeView);
  const studyMode = useAppSelector((s) => s.studyMode);
  const readingLens = useAppSelector((s) => s.readingLens);
  const isBlueprintOpen = useAppSelector((s) => s.isBlueprintOpen);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const currentSegIndex = useAppSelector((s) => s.currentSegIndex);
  const highlightedKushyaId = useAppSelector((s) => s.highlightedKushyaId);
  const kinyanRevealed = useAppSelector((s) => s.kinyanRevealed);
  const studyRevision = useAppSelector((s) => s.studyRevision);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const heatMap = useMemo(
    () => (currentMaamar !== null ? computeSegmentHeatMap(currentMaamar) : {}),
    [currentMaamar],
  );
  const blueprintNodes = useMemo(
    () =>
      currentMaamar !== null && isBlueprintOpen
        ? buildMaamarBlueprintNodes(currentMaamar)
        : [],
    [currentMaamar, isBlueprintOpen],
  );

  if (currentMaamar === null || activeView !== "reader") {
    return (
      <div
        id="maamar-mini-outline"
        className="maamar-mini-outline hidden no-print"
        role="navigation"
        aria-label={dict.miniOutlineAria}
      />
    );
  }

  const bodySegs = currentMaamar.segments.filter(
    (s) => !(s.discourse_role === "year_header" && s.source_raw.length < 40),
  );
  const activeSeg =
    bodySegs.find((s) => s.seg_index === currentSegIndex) ?? bodySegs[0];
  const activeStep = activeSeg?.step_he ?? "";
  const learned =
    studyRevision >= 0 ? isMaamarLearned(currentMaamar.maamar_id) : false;
  const hasIyun = (currentMaamar.parallels ?? []).some(
    (p) => (p.tier ?? "iyun") === "iyun",
  );

  const jumpToSelector = (selector: string): void => {
    document
      .querySelector(selector)
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const jumpToSeg = (segIndex: number, kushyaId?: string | null): void => {
    if (kushyaId !== undefined) {
      const url = actions.buildReaderRouteUrl?.({
        maamarId: currentMaamar.maamar_id,
        seg: segIndex,
        sub: null,
        kushya: kushyaId,
        revealed: serializeRevealedSet(kinyanRevealed),
      });
      if (url !== undefined) {
        actions.navigate?.(url, { info: { source: "kushya" } });
        return;
      }
    }
    document
      .getElementById(`seg-${String(segIndex)}`)
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const showMavoPill = readingLens >= 2 || studyMode === "kinyan";
  const showHearotPill = readingLens >= 2;
  const showIyunPill = readingLens >= 3 && hasIyun;

  return (
    <>
      <div
        id="maamar-mini-outline"
        className="maamar-mini-outline no-print"
        role="navigation"
        aria-label={dict.miniOutlineAria}
      >
        <div className="mini-outline-pills" dir={dir}>
          {showMavoPill && (
            <button
              type="button"
              className="mini-pill"
              data-jump-target=".mavo-box"
              onClick={() => {
                jumpToSelector(".mavo-box");
              }}
            >
              {uiLang === "en" ? "Mavo" : "מבוא"}
            </button>
          )}

          {bodySegs.slice(0, 12).map((s) => {
            const lbl =
              uiLang === "en" ? String(s.seg_index) : intToGematria(s.seg_index);
            const isAct = s.seg_index === currentSegIndex;
            const heat = heatMap[s.seg_index] ?? 0.25;
            return (
              <button
                key={s.seg_index}
                type="button"
                className={`mini-pill mini-pill-with-heat${isAct ? " active" : ""}`}
                data-jump-seg={s.seg_index}
                data-seg-heat={heat}
                onClick={() => {
                  jumpToSeg(s.seg_index);
                }}
              >
                <span>{lbl}</span>
                <span
                  className="mini-pill-heat"
                  style={{ "--heat": String(heat) } as CSSProperties}
                  aria-hidden="true"
                />
              </button>
            );
          })}

          {showHearotPill && (
            <button
              type="button"
              className="mini-pill"
              data-jump-target=".hearot-section"
              onClick={() => {
                jumpToSelector(".hearot-section");
              }}
            >
              {uiLang === "en" ? "Sources" : "הערות"}
            </button>
          )}

          {showIyunPill && (
            <button
              type="button"
              className="mini-pill"
              data-jump-target=".iyunim-box"
              onClick={() => {
                jumpToSelector(".iyunim-box");
              }}
            >
              {uiLang === "en" ? "Iyunim" : "עיונים"}
            </button>
          )}
        </div>

        {activeStep !== "" && (
          <div className="mini-outline-step" dir="rtl" title={activeStep}>
            {activeStep}
          </div>
        )}

        <div className="mini-outline-actions" dir={dir}>
          <button
            type="button"
            id="btn-toggle-blueprint"
            className={`mini-pill${isBlueprintOpen ? " active" : ""}`}
            aria-expanded={isBlueprintOpen}
            onClick={() => actions.toggleBlueprint?.()}
          >
            <BlueprintIcon size={13} />
            <span>{dict.blueprintToggleBtn}</span>
          </button>

          <button
            type="button"
            id="btn-toggle-learned"
            className={`learned-toggle-btn${learned ? " is-learned" : ""}`}
            aria-pressed={learned}
            onClick={() => actions.toggleLearned?.(currentMaamar.maamar_id)}
          >
            {learned ? (
              <>
                <CheckIcon size={13} />
                {dict.learnedBadge}
              </>
            ) : (
              dict.markLearned
            )}
          </button>
        </div>
      </div>

      {isBlueprintOpen && (
        <ArgumentBlueprint
          maamar={currentMaamar}
          nodes={blueprintNodes}
          uiLang={uiLang}
          isKinyan={studyMode === "kinyan"}
          kinyanRevealed={kinyanRevealed}
          highlightedKushyaId={highlightedKushyaId}
          currentSegIndex={currentSegIndex}
          onJumpSeg={jumpToSeg}
        />
      )}
    </>
  );
});
