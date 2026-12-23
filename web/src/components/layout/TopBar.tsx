import { memo, useEffect, useState, type ReactNode } from "react";
import { getMistakeCount } from "../../../mistake-store.ts";
import { formatHebrewYearDisplay, getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { ActiveView } from "../../types/corpus.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import {
  BookmarkIcon,
  BrandLogo,
  DisplayPrefsIcon,
  FlagIcon,
  GitHubIcon,
  SearchIcon,
  TocIcon,
  VerificationSeal,
} from "../common/Icons.tsx";

const GITHUB_REPO_URL = safeHttpUrl("https://github.com/SLaks/shem-mishmuel");
const TRUST_COUNTS_CACHE_KEY = "sm_trust_counts_v1";

function readCachedTrustCounts(): readonly [number, number] | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = sessionStorage.getItem(TRUST_COUNTS_CACHE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (
      Array.isArray(parsed) &&
      parsed.length === 2 &&
      typeof parsed[0] === "number" &&
      typeof parsed[1] === "number" &&
      parsed[0] > 0 &&
      parsed[1] > 0
    ) {
      return [parsed[0], parsed[1]];
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

interface MainTabSpec {
  readonly view: ActiveView;
  readonly fullLabel: string;
  readonly shortLabel: string;
}

export const TopBar = memo(function TopBar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const activeView = useAppSelector((s) => s.activeView);
  const isDisplayPrefsOpen = useAppSelector((s) => s.isDisplayPrefsOpen);
  const isMobileControlsOpen = useAppSelector((s) => s.isMobileControlsOpen);
  const isMobileTocOpen = useAppSelector((s) => s.isMobileTocOpen);
  const manifest = useAppSelector((s) => s.manifest);
  const mainTabHrefs = useAppSelector((s) => s.mainTabHrefs);
  const provenanceHref = useAppSelector((s) => s.provenanceHref);
  const mistakeRevision = useAppSelector((s) => s.mistakeRevision);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const tocById = useAppSelector((s) => s.tocById);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const currentTocEntry = currentMaamarId !== null ? tocById[currentMaamarId] : undefined;
  const pieceTitleHe =
    activeView === "reader"
      ? (currentMaamar?.title.header_he ?? currentTocEntry?.header_he ?? "")
      : "";
  const pieceYearHe =
    activeView === "reader"
      ? formatHebrewYearDisplay(currentMaamar?.year.hebrew ?? currentTocEntry?.year_he ?? "")
      : "";

  // `mistakeRevision` dependency ensures live badge count updates immediately on store mutations
  const mistakeCount = mistakeRevision >= 0 ? getMistakeCount() : 0;

  const [cachedTrustCounts] = useState<readonly [number, number] | null>(() =>
    readCachedTrustCounts(),
  );
  const liveTotalMaamarim = manifest?.verification_summary.total_maamarim ?? 0;
  const liveVerifiedLinks =
    manifest?.verification_summary !== undefined
      ? manifest.verification_summary.citations_verified_deterministic +
        manifest.verification_summary.citations_verified_blind_agent +
        manifest.verification_summary.parallels_verified_blind_agent
      : 0;

  useEffect(() => {
    if (liveTotalMaamarim > 0 && liveVerifiedLinks > 0) {
      try {
        sessionStorage.setItem(
          TRUST_COUNTS_CACHE_KEY,
          JSON.stringify([liveTotalMaamarim, liveVerifiedLinks]),
        );
      } catch {
        // ignore storage errors
      }
    }
  }, [liveTotalMaamarim, liveVerifiedLinks]);

  const effectiveCounts: readonly [number, number] | null =
    liveTotalMaamarim > 0 && liveVerifiedLinks > 0
      ? [liveTotalMaamarim, liveVerifiedLinks]
      : cachedTrustCounts;

  let trustText = dict.trustDefault;
  let trustCompactText = "";
  if (effectiveCounts !== null) {
    trustText = dict.trustSummary(effectiveCounts[0], effectiveCounts[1]);
    trustCompactText = dict.trustCompact(effectiveCounts[0], effectiveCounts[1]);
  }

  const tabs: readonly MainTabSpec[] = [
    {
      view: "reader",
      fullLabel: dict.tabReader,
      shortLabel: dict.tabReaderShort,
    },
    {
      view: "topics",
      fullLabel: dict.tabTopics,
      shortLabel: dict.tabTopicsShort,
    },
    {
      view: "sources",
      fullLabel: dict.tabSources,
      shortLabel: dict.tabSourcesShort,
    },
    {
      view: "themes",
      fullLabel: dict.tabThemes,
      shortLabel: dict.tabThemesShort,
    },
  ];

  return (
    <>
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
            <TocIcon size={18} className="btn-svg-icon" />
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
            <div className="brand-emblem" aria-hidden="true">
              <BrandLogo size={38} />
            </div>
            <div className="brand-titles" dir={dir}>
              <h1 className="brand-main" dir={dir}>
                {dict.brandMain}
              </h1>
              <span className="brand-sub" dir={dir} title={dict.brandSub}>
                {dict.brandSubShort}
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
          <DisplayPrefsIcon size={16} className="btn-svg-icon" />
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
            <SearchIcon size={17} />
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
            <BookmarkIcon size={17} />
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
            <FlagIcon size={17} />
            <span className="mobile-only-label" dir={dir}>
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

          <button
            type="button"
            id="btn-display-prefs"
            className={`icon-btn${isDisplayPrefsOpen ? " active" : ""}`}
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
            <DisplayPrefsIcon size={17} />
            <span className="mobile-only-label" dir={dir}>
              {dict.mobileDisplayShort}
            </span>
          </button>

          {GITHUB_REPO_URL !== "" && (
            <a
              id="btn-github-link"
              className="icon-btn"
              href={GITHUB_REPO_URL}
              target="_blank"
              rel="noopener noreferrer"
              title={dict.githubLinkTitle}
              aria-label={dict.githubLinkTitle}
              dir={dir}
            >
              <GitHubIcon size={17} />
              <span className="mobile-only-label" dir={dir}>
                GitHub
              </span>
            </a>
          )}

          <a
            id="btn-audit-modal"
            className="trust-pill"
            href={provenanceHref}
            title={`${dict.auditBtnTitle} — ${trustText}`}
            aria-label={`${dict.auditBtnTitle} — ${trustText}`}
            dir={dir}
          >
            <VerificationSeal status="blind" size={14} />
            <span id="trust-pill-text" className="trust-pill-full" dir={dir}>
              {trustText}
            </span>
            {trustCompactText !== "" && (
              <span className="trust-pill-compact" dir="ltr" aria-hidden="true">
                {trustCompactText}
              </span>
            )}
          </a>
        </div>
      </div>

      {(pieceYearHe !== "" || pieceTitleHe !== "") && (
        <div className="topbar-piece-bar">
          <button
            type="button"
            className="topbar-current-piece"
            dir="rtl"
            title={
              pieceYearHe !== "" && pieceTitleHe !== ""
                ? `${pieceYearHe} · ${pieceTitleHe}`
                : pieceTitleHe || pieceYearHe
            }
            onClick={() => {
              const prefersReduced =
                typeof window.matchMedia === "function" &&
                window.matchMedia("(prefers-reduced-motion: reduce)").matches;
              window.scrollTo({ top: 0, behavior: prefersReduced ? "auto" : "smooth" });
            }}
          >
            {pieceYearHe !== "" && (
              <span className="topbar-piece-year" dir="rtl">
                {pieceYearHe}
              </span>
            )}
            {pieceYearHe !== "" && pieceTitleHe !== "" && (
              <span className="topbar-piece-sep" aria-hidden="true">
                ·
              </span>
            )}
            {pieceTitleHe !== "" && (
              <span className="topbar-piece-title" dir="rtl">
                {pieceTitleHe}
              </span>
            )}
          </button>
        </div>
      )}
    </>
  );
});
