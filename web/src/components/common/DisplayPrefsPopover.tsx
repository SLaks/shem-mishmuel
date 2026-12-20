import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Density, FontFamily, Theme } from "../../types/corpus.ts";
import styles from "./DisplayPrefsPopover.module.css";
import { HalfMoonIcon, MoonIcon, SunIcon } from "./Icons.tsx";

export const DisplayPrefsPopover = memo(function DisplayPrefsPopover(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const isDisplayPrefsOpen = useAppSelector((s) => s.isDisplayPrefsOpen);
  const curTheme = useAppSelector((s) => s.theme);
  const fontFamily = useAppSelector((s) => s.fontFamily);
  const fontScale = useAppSelector((s) => s.fontScale);
  const showNikud = useAppSelector((s) => s.showNikud);
  const showPunct = useAppSelector((s) => s.showPunct);
  const density = useAppSelector((s) => s.density);
  const inlineRt = useAppSelector((s) => s.inlineRt);
  const inlineTypos = useAppSelector((s) => s.inlineTypos);
  const quietMarkup = useAppSelector((s) => s.quietMarkup);
  const showInlineSubheadings = useAppSelector((s) => s.showInlineSubheadings);
  const showPivotBold = useAppSelector((s) => s.showPivotBold);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const themes: readonly (readonly [Theme, string])[] = [
    ["light", dict.prefsThemeLight],
    ["sepia", dict.prefsThemeSepia],
    ["dark", dict.prefsThemeDark],
  ];

  const fonts: readonly (readonly [FontFamily, string])[] = [
    ["frank", "Frank Ruhl"],
    ["sbl", "SBL Hebrew"],
    ["david", "David Libre"],
  ];

  const densities: readonly (readonly [Density, string])[] = [
    ["compact", dict.prefsDensityCompact],
    ["standard", dict.prefsDensityStandard],
    ["spacious", dict.prefsDensitySpacious],
  ];

  const popoverClass = styles["popover"] ?? "";
  const groupLabelClass = styles["groupLabel"] ?? "";
  const groupHeaderRowClass = styles["groupHeaderRow"] ?? "";
  const segmentedClass = styles["segmented"] ?? "";
  const segmentedTwoClass = styles["segmentedTwo"] ?? "";
  const scaleRowClass = styles["scaleRow"] ?? "";
  const scaleReadoutClass = styles["scaleReadout"] ?? "";
  const toggleRowClass = styles["toggleRow"] ?? "";
  const dividerClass = styles["divider"] ?? "";

  const themeIcon =
    curTheme === "dark" ? (
      <SunIcon size={14} />
    ) : curTheme === "sepia" ? (
      <HalfMoonIcon size={14} />
    ) : (
      <MoonIcon size={14} />
    );

  return (
    // Stop propagation inside the dialog so clicks/keys do not dismiss it via document listeners.
    // eslint-disable-next-line jsx-a11y-x/no-noninteractive-element-interactions
    <div
      id="display-prefs-popover"
      className={`${popoverClass} no-print${isDisplayPrefsOpen ? "" : " hidden"}`}
      role="dialog"
      aria-label={dict.displayPrefsTitle}
      tabIndex={-1}
      onClick={(e) => {
        e.stopPropagation();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Escape") {
          e.stopPropagation();
        }
      }}
    >
      <div dir={dir}>
        <div className={groupHeaderRowClass}>
          <div className={groupLabelClass}>{dict.prefsThemeLabel}</div>
          <button
            type="button"
            id="btn-theme-toggle"
            className="icon-btn"
            title={dict.themeBtnTitle}
            aria-label={dict.themeBtnTitle}
            dir={dir}
            onClick={() => actions.cycleTheme?.()}
          >
            <span id="theme-toggle-icon" aria-hidden="true">
              {themeIcon}
            </span>
          </button>
        </div>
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
        <div className={groupLabelClass}>{dict.prefsScaleLabel}</div>
        <div className={scaleRowClass} role="group" aria-label={dict.fontSizeAria}>
          <button
            type="button"
            id="btn-font-dec"
            className="prefs-opt-btn"
            title={dict.fontDecTitle}
            aria-label={dict.fontDecTitle}
            dir={dir}
            onClick={() => actions.stepFontScale?.(-0.08)}
          >
            {dict.fontDec}
          </button>
          <span className={scaleReadoutClass} dir="ltr">
            {String(Math.round(fontScale * 100))}%
          </span>
          <button
            type="button"
            id="btn-font-inc"
            className="prefs-opt-btn"
            title={dict.fontIncTitle}
            aria-label={dict.fontIncTitle}
            dir={dir}
            onClick={() => actions.stepFontScale?.(0.08)}
          >
            {dict.fontInc}
          </button>
        </div>
      </div>

      <div dir={dir}>
        <div className={groupLabelClass}>{dict.prefsTextLabel}</div>
        <div className={segmentedTwoClass}>
          <button
            type="button"
            id="btn-toggle-nikud"
            className={`prefs-opt-btn${showNikud ? " active" : ""}`}
            aria-pressed={showNikud}
            title={dict.nikudBtnTitle}
            dir={dir}
            onClick={() => actions.toggleNikud?.()}
          >
            {dict.nikudBtn}
          </button>
          <button
            type="button"
            id="btn-toggle-punct"
            className={`prefs-opt-btn${showPunct ? " active" : ""}`}
            aria-pressed={showPunct}
            title={dict.punctBtnTitle}
            dir={dir}
            onClick={() => actions.togglePunct?.()}
          >
            {dict.punctBtn}
          </button>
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

      <div dir={dir}>
        <div className={groupLabelClass}>{dict.prefsLanguageLabel}</div>
        <div
          className={segmentedTwoClass}
          id="lang-switcher"
          role="group"
          aria-label={dict.langSwitchTitle}
        >
          <button
            type="button"
            className={`prefs-opt-btn lang-btn${uiLang === "he" ? " active" : ""}`}
            data-lang="he"
            dir="rtl"
            aria-pressed={uiLang === "he"}
            title="תוויות ממשק בעברית (L)"
            onClick={() => actions.setUiLanguage?.("he")}
          >
            עב
          </button>
          <button
            type="button"
            className={`prefs-opt-btn lang-btn${uiLang === "en" ? " active" : ""}`}
            data-lang="en"
            dir="ltr"
            aria-pressed={uiLang === "en"}
            title="English UI Labels (L)"
            onClick={() => actions.setUiLanguage?.("en")}
          >
            EN
          </button>
        </div>
      </div>

      <div className={dividerClass} />

      <label className={toggleRowClass} dir={dir}>
        <span>{dict.prefsInlineSubheadings}</span>
        <input
          type="checkbox"
          id="pref-inline-subheadings"
          checked={showInlineSubheadings}
          onChange={(e) => {
            actions.setInlinePref?.("showInlineSubheadings", e.target.checked);
          }}
        />
      </label>

      <label className={toggleRowClass} dir={dir}>
        <span>{dict.prefsPivotBold}</span>
        <input
          type="checkbox"
          id="pref-pivot-bold"
          checked={showPivotBold}
          onChange={(e) => {
            actions.setInlinePref?.("showPivotBold", e.target.checked);
          }}
        />
      </label>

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
