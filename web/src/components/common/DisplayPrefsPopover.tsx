import type { ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Density, FontFamily, Theme } from "../../types/corpus.ts";

export function DisplayPrefsPopover(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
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

  return (
    <>
      <div dir={dir}>
        <div className="prefs-group-label">{dict.prefsThemeLabel}</div>
        <div className="prefs-segmented">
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
        <div className="prefs-group-label">{dict.prefsFontLabel}</div>
        <div className="prefs-segmented">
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
        <div className="prefs-group-label">{dict.prefsDensityLabel}</div>
        <div className="prefs-segmented">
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

      <label className="prefs-toggle-row" dir={dir}>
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

      <label className="prefs-toggle-row" dir={dir}>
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

      <label className="prefs-toggle-row" dir={dir}>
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
    </>
  );
}
