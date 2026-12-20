import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { ChevronEndIcon, ChevronStartIcon, CloseIcon } from "../common/Icons.tsx";

export const GraphTrailBar = memo(function GraphTrailBar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const trail = useAppSelector((s) => s.graphTrail);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  if (trail === null || trail.stops.length === 0) return null;

  const curIdx = Math.max(0, Math.min(trail.stops.length - 1, trail.currentIndex));
  const curStop = trail.stops[curIdx];
  const hasPrev = curIdx > 0;
  const hasNext = curIdx + 1 < trail.stops.length;

  return (
    <div
      id="graph-trail-bar"
      className="graph-trail-bar no-print"
      role="region"
      aria-label={dict.graphTrailBarLabel(trail.titleHe, curIdx + 1, trail.stops.length)}
      dir={dir}
    >
      <div className="graph-trail-lead" dir={dir}>
        <strong className="graph-trail-title" dir={dir}>
          {dict.graphTrailBarLabel(trail.titleHe, curIdx + 1, trail.stops.length)}
        </strong>
        {curStop !== undefined && (
          <span className="graph-trail-stop-meta" dir="rtl">
            {curStop.labelHe}
            {curStop.edgeLabelHe !== undefined && curStop.edgeLabelHe !== ""
              ? ` · ${curStop.edgeLabelHe}`
              : ""}
          </span>
        )}
      </div>

      <div className="graph-trail-actions" dir={dir}>
        <button
          type="button"
          className="subtle-btn"
          disabled={!hasPrev}
          dir={dir}
          onClick={() => actions.stepGraphTrail?.(-1)}
        >
          <ChevronStartIcon size={14} />
          <span>{dict.graphTrailPrev}</span>
        </button>
        <button
          type="button"
          className="subtle-btn"
          disabled={!hasNext}
          dir={dir}
          onClick={() => actions.stepGraphTrail?.(1)}
        >
          <span>{dict.graphTrailNext}</span>
          <ChevronEndIcon size={14} />
        </button>
        <button
          type="button"
          className="subtle-btn"
          aria-label={dict.graphTrailExit}
          title={dict.graphTrailExit}
          dir={dir}
          onClick={() => actions.exitGraphTrail?.()}
        >
          <CloseIcon size={14} />
          <span>{dict.graphTrailExit}</span>
        </button>
      </div>
    </div>
  );
});
