import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { ReadingLensLevel } from "../../types/corpus.ts";

interface LensStopSpec {
  readonly level: ReadingLensLevel;
  readonly label: string;
  readonly title: string;
}

export const ReadingLensBar = memo(function ReadingLensBar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const studyMode = useAppSelector((s) => s.studyMode);
  const readingLens = useAppSelector((s) => s.readingLens);
  const actionsReady = useAppSelector((s) => s.actionsReady);
  // Ensure lens/mode hrefs recompute whenever reader route state changes.
  useAppSelector(
    (s) =>
      `${s.currentMaamarId ?? ""}|${String(s.currentSegIndex ?? "")}|${String(s.currentSubSegIndex ?? "")}|${s.highlightedKushyaId ?? ""}|${s.tocAxis}|${s.tocQuery}|${String(s.activeDrawerFootnoteNum ?? "")}|${s.activeDrawerAuditId ?? ""}|${s.activeDrawerParallelId ?? ""}|${s.activeModalType ?? ""}|${String(s.readingLens)}|${s.studyMode}`,
  );

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isKinyan = studyMode === "kinyan";

  const stops: readonly LensStopSpec[] = [
    { level: 0, label: dict.lens0Label, title: dict.lens0Title },
    { level: 1, label: dict.lens1Label, title: dict.lens1Title },
    { level: 2, label: dict.lens2Label, title: dict.lens2Title },
    { level: 3, label: dict.lens3Label, title: dict.lens3Title },
    { level: 4, label: dict.lens4Label, title: dict.lens4Title },
  ];

  const kinyanHref =
    (actionsReady
      ? actions.buildStudyModeUrl?.(isKinyan ? "elucidated" : "kinyan")
      : undefined) ?? (isKinyan ? "/" : "/?mode=kinyan");

  return (
    <div className="reading-lens-group" dir={dir}>
      <div
        className="mode-segmented lens-scrubber"
        role="group"
        aria-label={dict.readingLensAria}
        dir={dir}
      >
        {stops.map((stop) => {
          const active = !isKinyan && readingLens === stop.level;
          const fallbackHref =
            stop.level === 3 ? "/" : `/?lens=${String(stop.level)}`;
          const href =
            (actionsReady
              ? actions.buildReadingLensUrl?.(stop.level)
              : undefined) ?? fallbackHref;
          return (
            <a
              key={stop.level}
              className={`study-mode-btn lens-stop-btn${active ? " active" : ""}`}
              data-lens={stop.level}
              href={href}
              aria-current={active ? "true" : undefined}
              title={stop.title}
              dir={dir}
            >
              <span className="lens-stop-num" aria-hidden="true" dir="ltr">
                {stop.level}
              </span>
              <span>{stop.label}</span>
            </a>
          );
        })}
      </div>

      <a
        className={`study-mode-btn kinyan-toggle-pill${isKinyan ? " active" : ""}`}
        data-mode="kinyan"
        href={kinyanHref}
        aria-current={isKinyan ? "true" : undefined}
        title={dict.modeKinyanTitle}
        dir={dir}
      >
        {dict.modeKinyan}
      </a>
    </div>
  );
});
