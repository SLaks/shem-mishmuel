import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { ActiveView } from "../../types/corpus.ts";
import { getMistakeCount } from "../../../mistake-store.js";

interface MainTabSpec {
  readonly view: ActiveView;
  readonly icon: string;
  readonly fullLabel: string;
  readonly shortLabel: string;
}

export const TopBar = memo(function TopBar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const theme = useAppSelector((s) => s.theme);
  const activeView = useAppSelector((s) => s.activeView);
  const showNikud = useAppSelector((s) => s.showNikud);
  const showPunct = useAppSelector((s) => s.showPunct);
  const isDisplayPrefsOpen = useAppSelector((s) => s.isDisplayPrefsOpen);
  const isMobileControlsOpen = useAppSelector((s) => s.isMobileControlsOpen);
  const isMobileTocOpen = useAppSelector((s) => s.isMobileTocOpen);
  const manifest = useAppSelector((s) => s.manifest);
  const mainTabHrefs = useAppSelector((s) => s.mainTabHrefs);
  const provenanceHref = useAppSelector((s) => s.provenanceHref);
  const mistakeRevision = useAppSelector((s) => s.mistakeRevision);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  // `mistakeRevision` dependency ensures live badge count updates immediately on store mutations
  const mistakeCount = mistakeRevision >= 0 ? getMistakeCount() : 0;

  let trustText = dict.trustDefault;
  if (manifest?.verification_summary !== undefined) {
    const vs = manifest.verification_summary;
    const totalVerifiedLinks =
      vs.citations_verified_deterministic +
      vs.citations_verified_blind_agent +
      vs.parallels_verified_blind_agent;
    trustText = dict.trustSummary(vs.total_maamarim, totalVerifiedLinks);
  }

  const tabs: readonly MainTabSpec[] = [
    {
      view: "reader",
      icon: "📖",
      fullLabel: dict.tabReader,
      shortLabel: dict.tabReaderShort,
    },
    {
      view: "topics",
      icon: "🧭",
      fullLabel: dict.tabTopics,
      shortLabel: dict.tabTopicsShort,
    },
    {
      view: "sources",
      icon: "📜",
      fullLabel: dict.tabSources,
      shortLabel: dict.tabSourcesShort,
    },
    {
      view: "themes",
      icon: "✨",
      fullLabel: dict.tabThemes,
      shortLabel: dict.tabThemesShort,
    },
  ];

  const themeIcon = theme === "dark" ? "☀" : theme === "sepia" ? "◐" : "☾";
  const themeLabel =
    theme === "dark"
      ? dict.themeLightShort
      : theme === "sepia"
        ? dict.themeSepiaShort
        : dict.themeDarkShort;

  return (
    <div className="top-bar-inner">
      <div className="header-start">
        <button
          type="button"
          id="btn-mobile-toc"
          className="mobile-bar-btn mobile-only"
          aria-controls="toc-sidebar"
          aria-expanded={isMobileTocOpen}
          title={dict.mobileTocTitle}
          aria-label={dict.mobileTocTitle}
          dir={dir}
          onClick={() => actions.toggleMobileToc?.()}
        >
          <svg
            className="btn-svg-icon"
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <line x1="3" y1="6" x2="21" y2="6" />
            <line x1="3" y1="12" x2="21" y2="12" />
            <line x1="3" y1="18" x2="21" y2="18" />
          </svg>
          <span className="mobile-btn-label" dir={dir}>
            {dict.mobileTocShort}
          </span>
        </button>

        <a
          className="brand-group"
          id="brand-home"
          href="/"
          title={dict.brandHomeTitle}
          dir={dir}
        >
          <div className="brand-emblem" dir={dir}>
            {dict.brandEmblem}
          </div>
          <div className="brand-titles" dir={dir}>
            <h1 className="brand-main" dir={dir}>
              {dict.brandMain}
            </h1>
            <span className="brand-sub" dir={dir}>
              {dict.brandSub}
            </span>
          </div>
        </a>
      </div>

      <button
        type="button"
        id="btn-mobile-controls"
        className={`mobile-bar-btn mobile-only${isMobileControlsOpen ? " active" : ""}`}
        aria-controls="toolbar-actions"
        aria-expanded={isMobileControlsOpen}
        title={dict.mobileDisplayTitle}
        aria-label={dict.mobileDisplayTitle}
        dir={dir}
        onClick={() => actions.toggleMobileControls?.()}
      >
        <svg
          className="btn-svg-icon"
          width="17"
          height="17"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <line x1="4" y1="21" x2="4" y2="14" />
          <line x1="4" y1="10" x2="4" y2="3" />
          <line x1="12" y1="21" x2="12" y2="12" />
          <line x1="12" y1="8" x2="12" y2="3" />
          <line x1="20" y1="21" x2="20" y2="16" />
          <line x1="20" y1="12" x2="20" y2="3" />
          <line x1="1" y1="14" x2="7" y2="14" />
          <line x1="9" y1="8" x2="15" y2="8" />
          <line x1="17" y1="16" x2="23" y2="16" />
        </svg>
        <span className="mobile-btn-label" dir={dir}>
          {dict.mobileDisplayShort}
        </span>
      </button>

      <nav className="main-tabs" aria-label={dict.mainNavAria} dir={dir}>
        {tabs.map((tab) => {
          const isActive = activeView === tab.view;
          return (
            <a
              key={tab.view}
              className={`main-tab${isActive ? " active" : ""}`}
              data-view={tab.view}
              href={mainTabHrefs[tab.view]}
              aria-current={isActive ? "page" : undefined}
              title={tab.fullLabel}
              dir={dir}
            >
              <span className="tab-icon" aria-hidden="true">
                {tab.icon}
              </span>
              <span className="tab-label-full" dir={dir}>
                {tab.fullLabel}
              </span>
              <span className="tab-label-short" dir={dir}>
                {tab.shortLabel}
              </span>
            </a>
          );
        })}
      </nav>

      <div
        id="toolbar-actions"
        className={`toolbar-actions${isMobileControlsOpen ? " mobile-open" : ""}`}
        dir={dir}
      >
        <button
          type="button"
          id="btn-open-search"
          className="icon-btn"
          title={dict.searchBtnTitle}
          aria-label={dict.searchBtnTitle}
          dir={dir}
          onClick={() => actions.openSearchModal?.()}
        >
          {"🔍 "}
          <span className="btn-label-inline" dir={dir}>
            {dict.searchBtnShort}
          </span>
        </button>

        <button
          type="button"
          id="btn-open-study"
          className="icon-btn"
          title={dict.studyHubBtnTitle}
          aria-label={dict.studyHubBtnTitle}
          dir={dir}
          onClick={() => actions.openStudyHubModal?.()}
        >
          {"🔖 "}
          <span className="btn-label-inline" dir={dir}>
            {dict.studyHubBtnShort}
          </span>
        </button>

        <button
          type="button"
          id="btn-open-mistakes"
          className="icon-btn"
          title={dict.mistakesBtnTitle}
          aria-label={dict.mistakesBtnTitle}
          dir={dir}
          onClick={() => actions.openMistakeReportFromTopbar?.()}
        >
          {"🚩 "}
          <span className="btn-label-inline mobile-only-label" dir={dir}>
            {dict.mistakesBtnShort}
          </span>
          <span
            id="mistakes-count-badge"
            className={`mistakes-count-badge${mistakeCount === 0 ? " hidden" : ""}`}
            aria-hidden="true"
          >
            {mistakeCount}
          </span>
        </button>

        <a
          id="btn-audit-modal"
          className="trust-pill"
          href={provenanceHref}
          title={dict.auditBtnTitle}
          dir={dir}
        >
          <span className="trust-dot" aria-hidden="true" />
          <span id="trust-pill-text" dir={dir}>
            {trustText}
          </span>
        </a>

        <div
          className="lang-segmented"
          id="lang-switcher"
          role="group"
          aria-label={dict.langSwitchTitle}
        >
          <button
            type="button"
            className={`lang-btn${uiLang === "he" ? " active" : ""}`}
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
            className={`lang-btn${uiLang === "en" ? " active" : ""}`}
            data-lang="en"
            dir="ltr"
            aria-pressed={uiLang === "en"}
            title="English UI Labels (L)"
            onClick={() => actions.setUiLanguage?.("en")}
          >
            EN
          </button>
        </div>

        <button
          type="button"
          id="btn-toggle-nikud"
          className={`icon-btn${showNikud ? " active" : ""}`}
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
          className={`icon-btn${showPunct ? " active" : ""}`}
          aria-pressed={showPunct}
          title={dict.punctBtnTitle}
          dir={dir}
          onClick={() => actions.togglePunct?.()}
        >
          {dict.punctBtn}
        </button>

        <div
          className="font-controls"
          role="group"
          aria-label={dict.fontSizeAria}
          dir={dir}
        >
          <button
            type="button"
            id="btn-font-dec"
            className="icon-btn"
            title={dict.fontDecTitle}
            aria-label={dict.fontDecTitle}
            dir={dir}
            onClick={() => actions.stepFontScale?.(-0.08)}
          >
            {dict.fontDec}
          </button>
          <button
            type="button"
            id="btn-font-inc"
            className="icon-btn"
            title={dict.fontIncTitle}
            aria-label={dict.fontIncTitle}
            dir={dir}
            onClick={() => actions.stepFontScale?.(0.08)}
          >
            {dict.fontInc}
          </button>
        </div>

        <button
          type="button"
          id="btn-display-prefs"
          className="icon-btn"
          aria-expanded={isDisplayPrefsOpen}
          aria-controls="display-prefs-popover"
          title={dict.displayPrefsTitle}
          aria-label={dict.displayPrefsTitle}
          dir={dir}
          onClick={(e) => {
            e.stopPropagation();
            actions.toggleDisplayPrefs?.();
          }}
        >
          ⚙
        </button>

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
          <span
            id="theme-toggle-label"
            className="mobile-only-label"
            dir={dir}
          >
            {themeLabel}
          </span>
        </button>
      </div>
    </div>
  );
});
