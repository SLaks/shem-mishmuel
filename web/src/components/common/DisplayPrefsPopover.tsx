import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Density, FontFamily, Theme } from "../../types/corpus.ts";
import styles from "./DisplayPrefsPopover.module.css";

export const DisplayPrefsPopover = memo(function DisplayPrefsPopover(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const isDisplayPrefsOpen = useAppSelector((s) => s.isDisplayPrefsOpen);
  const curTheme = useAppSelector((s) => s.theme);
  const fontFamily = useAppSelector((s) => s.fontFamily);
  const density = useAppSelector((s) => s.density);
  const inlineRt = useAppSelector((s) => s.inlineRt);
  const inlineTypos = useAppSelector((s) => s.inlineTypos);
  const quietMarkup = useAppSelector((s) => s.quietMarkup);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const themes: readonly (readonly [Theme, string])[] = [
    ["light", dict.prefsThemeLight],
    ["sepia", dict.prefsThemeSepia],
    ["dark", dict.prefsThemeDark],
  ];

  const fonts: readonly (readonly [FontFamily, string])[] = [
    ["sbl", "SBL Hebrew"],
    ["david", "David Libre"],
    ["frank", "Frank Ruhl"],
  ];

  const densities: readonly (readonly [Density, string])[] = [
    ["compact", dict.prefsDensityCompact],
    ["standard", dict.prefsDensityStandard],
    ["spacious", dict.prefsDensitySpacious],
  ];

  const popoverClass = styles["popover"] ?? "";
  const groupLabelClass = styles["groupLabel"] ?? "";
  const segmentedClass = styles["segmented"] ?? "";
  const toggleRowClass = styles["toggleRow"] ?? "";

  return (
    <div
      id="display-prefs-popover"
      className={`${popoverClass} no-print${isDisplayPrefsOpen ? "" : " hidden"}`}
      role="dialog"
      aria-label={dict.displayPrefsTitle}
      onClick={(e) => {
        e.stopPropagation();
      }}
    >
      <div dir={dir}>
        <div className={groupLabelClass}>{dict.prefsThemeLabel}</div>
        <div className={segmentedClass}>
          {themes.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`prefs-opt-btn${curTheme === key ? " active" : ""}`}
              aria-pressed={curTheme === key}
              data-pref-theme={key}
              onClick={() => {
                actions.applyTheme?.(key, true);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div dir={dir}>
        <div className={groupLabelClass}>{dict.prefsFontLabel}</div>
        <div className={segmentedClass}>
          {fonts.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`prefs-opt-btn${fontFamily === key ? " active" : ""}`}
              aria-pressed={fontFamily === key}
              data-pref-font={key}
              onClick={() => {
                actions.setFontFamily?.(key);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div dir={dir}>
        <div className={groupLabelClass}>{dict.prefsDensityLabel}</div>
        <div className={segmentedClass}>
          {densities.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`prefs-opt-btn${density === key ? " active" : ""}`}
              aria-pressed={density === key}
              data-pref-density={key}
              onClick={() => {
                actions.setDensity?.(key);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <label className={toggleRowClass} dir={dir}>
        <span>{dict.prefsInlineRt}</span>
        <input
          type="checkbox"
          id="pref-inline-rt"
          checked={inlineRt}
          onChange={(e) => {
            actions.setInlinePref?.("inlineRt", e.target.checked);
          }}
        />
      </label>

      <label className={toggleRowClass} dir={dir}>
        <span>{dict.prefsInlineTypos}</span>
        <input
          type="checkbox"
          id="pref-inline-typos"
          checked={inlineTypos}
          onChange={(e) => {
            actions.setInlinePref?.("inlineTypos", e.target.checked);
          }}
        />
      </label>

      <label className={toggleRowClass} dir={dir}>
        <span>{dict.prefsQuietMarkup}</span>
        <input
          type="checkbox"
          id="pref-quiet-markup"
          checked={quietMarkup}
          onChange={(e) => {
            actions.setInlinePref?.("quietMarkup", e.target.checked);
          }}
        />
      </label>
    </div>
  );
});
