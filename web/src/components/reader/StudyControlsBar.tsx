import type { ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { StudyMode } from "../../types/corpus.ts";

interface ModeSpec {
  readonly mode: StudyMode;
  readonly label: string;
  readonly title: string;
}

export function StudyControlsBar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const studyMode = useAppSelector((s) => s.studyMode);
  const focusMode = useAppSelector((s) => s.focusMode);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const modes: readonly ModeSpec[] = [
    {
      mode: "elucidated",
      label: dict.modeElucidated,
      title: dict.modeElucidatedTitle,
    },
    {
      mode: "pure",
      label: dict.modePure,
      title: dict.modePureTitle,
    },
    {
      mode: "kinyan",
      label: dict.modeKinyan,
      title: dict.modeKinyanTitle,
    },
  ];

  return (
    <div className="study-controls-bar no-print" dir={dir}>
      <div
        className="mode-segmented"
        role="group"
        aria-label={dict.studyModeAria}
        dir={dir}
      >
        {modes.map((m) => {
          const active = studyMode === m.mode;
          return (
            <a
              key={m.mode}
              className={`study-mode-btn${active ? " active" : ""}`}
              data-mode={m.mode}
              href={actions.buildStudyModeUrl?.(m.mode) ?? `/?mode=${m.mode}`}
              aria-current={active ? "true" : undefined}
              title={m.title}
              dir={dir}
            >
              {m.label}
            </a>
          );
        })}
      </div>

      <div className="reader-quick-actions">
        <button
          type="button"
          id="btn-focus-mode"
          className={`subtle-btn desktop-only-btn${focusMode ? " active" : ""}`}
          aria-pressed={focusMode}
          title={dict.focusBtnTitle}
          dir={dir}
          onClick={() => actions.toggleFocusMode?.()}
        >
          {dict.focusBtn}
        </button>
        <button
          type="button"
          id="btn-open-shortcuts"
          className="subtle-btn desktop-only-btn"
          title={dict.shortcutsBtnTitle}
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
          {dict.printBtn}
        </button>
      </div>
    </div>
  );
}
