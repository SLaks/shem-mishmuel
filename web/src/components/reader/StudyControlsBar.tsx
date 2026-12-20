import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import {
  CompassIcon,
  FocusIcon,
  PrintIcon,
  ShareLayerIcon,
  WordLookupIcon,
} from "../common/Icons.tsx";
import { ReadingLensBar } from "./ReadingLensBar.tsx";

export const StudyControlsBar = memo(function StudyControlsBar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const focusMode = useAppSelector((s) => s.focusMode);
  const wordLookupMode = useAppSelector((s) => s.wordLookupMode);
  const isCompassOpen = useAppSelector((s) => s.isCompassOpen);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  return (
    <div className="study-controls-bar no-print" dir={dir}>
      <ReadingLensBar />

      <div className="reader-quick-actions">
        <button
          type="button"
          id="btn-word-lookup-mode"
          className={`subtle-btn${wordLookupMode ? " active" : ""}`}
          aria-pressed={wordLookupMode}
          title={dict.wordLookupBtnTitle}
          dir={dir}
          onClick={() => actions.toggleWordLookupMode?.()}
        >
          <WordLookupIcon size={14} />
          <span>{dict.wordLookupBtn}</span>
        </button>

        <button
          type="button"
          id="btn-compass-graph"
          className={`subtle-btn${isCompassOpen ? " active" : ""}`}
          aria-expanded={isCompassOpen}
          aria-pressed={isCompassOpen}
          title={dict.compassBtnTitle}
          dir={dir}
          onClick={() => actions.toggleCompass?.()}
        >
          <CompassIcon size={14} />
          <span>{dict.compassBtn}</span>
        </button>

        <button
          type="button"
          id="btn-share-layer"
          className="subtle-btn"
          title={dict.shareLayerBtnTitle}
          dir={dir}
          onClick={() => {
            void actions.shareChavrusaLayer?.();
          }}
        >
          <ShareLayerIcon size={14} />
          <span>{dict.shareLayerBtn}</span>
        </button>

        <button
          type="button"
          id="btn-focus-mode"
          className={`subtle-btn desktop-only-btn${focusMode ? " active" : ""}`}
          aria-pressed={focusMode}
          title={dict.focusBtnTitle}
          dir={dir}
          onClick={() => actions.toggleFocusMode?.()}
        >
          <FocusIcon size={14} />
          {dict.focusBtn}
        </button>
        <button
          type="button"
          id="btn-open-shortcuts"
          className="subtle-btn desktop-only-btn"
          title={dict.shortcutsBtnTitle}
          aria-label={dict.shortcutsBtnTitle}
          dir={dir}
          onClick={() => actions.openShortcutsModal?.()}
        >
          ?
        </button>
        <button
          type="button"
          id="btn-print-maamar"
          className="subtle-btn"
          title={dict.printBtnTitle}
          dir={dir}
          onClick={() => actions.openPrintModal?.()}
        >
          <PrintIcon size={14} />
          {dict.printBtn}
        </button>
      </div>
    </div>
  );
});
