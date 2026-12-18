import { memo, type ReactNode } from "react";
import { isMaamarLearned } from "../../../study-store.js";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { intToGematria } from "../../utils/format.ts";
import { CheckIcon } from "../common/Icons.tsx";

export const MiniOutline = memo(function MiniOutline(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const activeView = useAppSelector((s) => s.activeView);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const currentSegIndex = useAppSelector((s) => s.currentSegIndex);
  const studyRevision = useAppSelector((s) => s.studyRevision);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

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

  const jumpToSeg = (segIndex: number): void => {
    document
      .getElementById(`seg-${String(segIndex)}`)
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div
      id="maamar-mini-outline"
      className="maamar-mini-outline no-print"
      role="navigation"
      aria-label={dict.miniOutlineAria}
    >
      <div className="mini-outline-pills" dir={dir}>
        <button
          type="button"
          className="mini-pill"
          data-jump-target=".mavo-box"
          onClick={() => { jumpToSelector(".mavo-box"); }}
        >
          {uiLang === "en" ? "Mavo" : "מבוא"}
        </button>

        {bodySegs.slice(0, 12).map((s) => {
          const lbl =
            uiLang === "en" ? String(s.seg_index) : intToGematria(s.seg_index);
          const isAct = s.seg_index === currentSegIndex;
          return (
            <button
              key={s.seg_index}
              type="button"
              className={`mini-pill${isAct ? " active" : ""}`}
              data-jump-seg={s.seg_index}
              onClick={() => { jumpToSeg(s.seg_index); }}
            >
              {lbl}
            </button>
          );
        })}

        <button
          type="button"
          className="mini-pill"
          data-jump-target=".hearot-section"
          onClick={() => { jumpToSelector(".hearot-section"); }}
        >
          {uiLang === "en" ? "Sources" : "הערות"}
        </button>

        {hasIyun && (
          <button
            type="button"
            className="mini-pill"
            data-jump-target=".iyunim-box"
            onClick={() => { jumpToSelector(".iyunim-box"); }}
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
  );
});
