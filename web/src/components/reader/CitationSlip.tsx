import { useQuery } from "@tanstack/react-query";
import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { attachBottomSheetSwipe } from "../../../bottom-sheet.js";
import { fetchMaamar, queryKeys } from "../../data/queries.ts";
import {
  authorNameUi,
  formatRefUi,
  getUiDir,
  getUiStrings,
  providerLabelUi,
  sectionTitleUi,
  seferTitleUi,
  streamLabelUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import {
  getLastLineAnchorRect,
  getSlipAnchorEl,
  getSlipOverlapCitIds,
  setSlipAnchorEl,
  setSlipOverlapCitIds,
} from "../../reader/popoverStore.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type {
  Citation,
  CollectiveMotifWitness,
  Parallel,
  SelfRef,
  UnresolvedSearchLink,
} from "../../types/corpus.ts";
import {
  cssEscapeId,
  intToGematria,
  isSourceTextUnavailable,
  safeHttpUrl,
} from "../../utils/format.ts";
import { getCitationSealStatus } from "../../utils/sealStatus.ts";
import { ChainChips } from "../common/ChainChips.tsx";
import { HighlightedExcerpt } from "../common/HighlightedExcerpt.tsx";
import {
  ChevronEndIcon,
  ChevronStartIcon,
  CloseIcon,
  ExternalLinkIcon,
  FlagIcon,
  VerificationSeal,
} from "../common/Icons.tsx";
import { SourceLicenseBar } from "../common/SourceLicenseBar.tsx";
import styles from "./CitationSlip.module.css";

type CitTabId = "witnesses" | "expounders" | "parallels" | "insefer" | "search" | "verify";
type ParTabId = "biur" | "verify";
type SrTabId = "context";

interface SlipCoords {
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly tickX: number;
  readonly placedAbove: boolean;
}

const MOBILE_SLIP_BREAKPOINT = 720;

function fallbackSearchLinksForCit(cit: Citation): readonly UnresolvedSearchLink[] {
  const q = (cit.display_ref_he ?? "").trim();
  if (q === "") return [];
  const enc = encodeURIComponent(q);
  return [
    {
      provider: "sefaria",
      label_he: "חפש בספריא",
      label_en: "Search Sefaria",
      url: `https://www.sefaria.org/search?q=${enc}`,
    },
    {
      provider: "wikisource_he",
      label_he: "חפש בויקיטקסט",
      label_en: "Search Hebrew Wikisource",
      url: `https://he.wikisource.org/w/index.php?search=${enc}`,
    },
    {
      provider: "web_search",
      label_he: "חיפוש בגוגל",
      label_en: "Google Search",
      url: `https://www.google.com/search?q=${encodeURIComponent(`"${q}"`)}`,
    },
  ];
}

function findFallbackAnchorEl(
  sheet: HTMLElement,
  cit: Citation | null,
  anchorIdx: number,
  par: Parallel | null,
  sr: SelfRef | null,
): HTMLElement | null {
  if (cit !== null) {
    const escaped = cssEscapeId(cit.citation_id);
    const exactAnchor = sheet.querySelector<HTMLElement>(
      `.cit-phrase[data-cit-id="${escaped}"][data-anchor-idx="${String(anchorIdx)}"], .cit-sup[data-cit-id="${escaped}"][data-anchor-idx="${String(anchorIdx)}"]`,
    );
    if (exactAnchor !== null) return exactAnchor;
    const byCit = sheet.querySelector<HTMLElement>(
      `.cit-phrase[data-cit-id="${escaped}"], .cit-sup[data-cit-id="${escaped}"]`,
    );
    if (byCit !== null) return byCit;
    return sheet.querySelector<HTMLElement>(`.heara-item[data-cit-id="${escaped}"]`);
  }
  if (par !== null) {
    const escaped = cssEscapeId(par.parallel_id);
    return sheet.querySelector<HTMLElement>(
      `.ayen-od-link[data-par-id="${escaped}"], .iyun-card [data-par-audit]`,
    );
  }
  if (sr !== null) {
    const escaped = cssEscapeId(sr.self_ref_id);
    return sheet.querySelector<HTMLElement>(`.self-ref-link[data-selfref-id="${escaped}"]`);
  }
  return null;
}

export const CitationSlip = memo(function CitationSlip(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);
  const cit = useAppSelector((s) => s.activeDrawerCit);
  const anchorIdx = useAppSelector((s) => s.activeDrawerAnchorIdx);
  const par = useAppSelector((s) => s.activeDrawerParallel);
  const sr = useAppSelector((s) => s.activeDrawerSelfRef);
  const sourcesByRef = useAppSelector((s) => s.sourcesByRef);
  const auditsById = useAppSelector((s) => s.auditsById);
  const collectiveMotifsById = useAppSelector((s) => s.collectiveMotifsById);
  const unresolvedById = useAppSelector((s) => s.unresolvedById);
  const unresolvedByCitId = useAppSelector((s) => s.unresolvedByCitId);
  const tocById = useAppSelector((s) => s.tocById);
  const maamarCache = useAppSelector((s) => s.maamarCache);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";

  const slipRef = useRef<HTMLElement | null>(null);
  const activeSpanRef = useRef<HTMLElement | null>(null);

  const activeKey =
    cit !== null
      ? `cit:${cit.citation_id}:${String(anchorIdx ?? 0)}`
      : par !== null
        ? `par:${par.parallel_id}`
        : sr !== null
          ? `sr:${sr.self_ref_id}`
          : "";

  const [tabState, setTabState] = useState<{
    readonly key: string;
    readonly citTab: CitTabId | null;
    readonly parTab: ParTabId | null;
    readonly srTab: SrTabId | null;
    readonly expanded: boolean;
  }>({ key: "", citTab: null, parTab: null, srTab: null, expanded: false });

  const activeCitTab = tabState.key === activeKey ? tabState.citTab : null;
  const activeParTab = tabState.key === activeKey ? tabState.parTab : null;
  const activeSrTab = tabState.key === activeKey ? tabState.srTab : null;
  const isExcerptExpanded = tabState.key === activeKey && tabState.expanded;

  const [coords, setCoords] = useState<SlipCoords | null>(null);
  const [isMobileViewport, setIsMobileViewport] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth < MOBILE_SLIP_BREAKPOINT : false,
  );

  // Self-ref target maamar lookup when active
  const srTargetMid =
    sr?.target_maamar_id !== undefined &&
    sr.target_maamar_id !== "" &&
    tocById[sr.target_maamar_id] !== undefined
      ? sr.target_maamar_id
      : null;
  const srTargetToc = srTargetMid !== null ? tocById[srTargetMid] : undefined;
  const srCachedTarget = srTargetMid !== null ? maamarCache[srTargetMid] : undefined;

  const { data: srQueriedTarget } = useQuery({
    queryKey:
      srTargetMid !== null && srTargetToc?.shard_path !== undefined
        ? queryKeys.maamar(srTargetMid, srTargetToc.shard_path)
        : (["corpus", "maamar", "slip-none"] as const),
    queryFn: () => fetchMaamar(srTargetMid ?? "", srTargetToc?.shard_path ?? ""),
    enabled: sr !== null && srTargetMid !== null && Boolean(srTargetToc?.shard_path),
    ...(srCachedTarget !== undefined ? { initialData: srCachedTarget } : {}),
  });

  useEffect(() => {
    if (srTargetMid !== null && srQueriedTarget !== undefined && srCachedTarget === undefined) {
      actions.cacheMaamar?.(srTargetMid, srQueriedTarget);
    }
  }, [actions, srCachedTarget, srQueriedTarget, srTargetMid]);

  const isOpen = cit !== null || par !== null || sr !== null;

  // Clear active highlight helper
  const clearSpanHighlight = useCallback((): void => {
    const prev = activeSpanRef.current;
    if (prev !== null) {
      prev.classList.remove("cit-active");
      prev.removeAttribute("aria-expanded");
      prev.removeAttribute("aria-controls");
      activeSpanRef.current = null;
    }
    const sheet = document.getElementById("sefer-sheet");
    if (sheet !== null) {
      sheet.querySelectorAll(".cit-active").forEach((node) => {
        node.classList.remove("cit-active");
      });
    }
  }, []);

  const recomputePosition = useCallback((): void => {
    if (!isOpen) return;
    const sheet = document.getElementById("sefer-sheet");
    const slipEl = slipRef.current;
    if (sheet === null || slipEl === null) return;

    const mobile = window.innerWidth < MOBILE_SLIP_BREAKPOINT;
    setIsMobileViewport(mobile);

    // Resolve origin element
    let anchorEl = getSlipAnchorEl();
    if (anchorEl === null || !sheet.contains(anchorEl)) {
      anchorEl = findFallbackAnchorEl(sheet, cit, anchorIdx ?? 0, par, sr);
    } else if (cit !== null) {
      const ids = (anchorEl.dataset["citIds"] ?? anchorEl.dataset["citId"] ?? "").split(" ");
      if (!ids.includes(cit.citation_id)) {
        anchorEl = findFallbackAnchorEl(sheet, cit, anchorIdx ?? 0, par, sr);
      }
    }

    clearSpanHighlight();
    if (anchorEl !== null) {
      anchorEl.classList.add("cit-active");
      anchorEl.setAttribute("aria-expanded", "true");
      anchorEl.setAttribute("aria-controls", "citation-slip");
      activeSpanRef.current = anchorEl;
    }

    if (mobile) {
      setCoords(null);
      return;
    }

    const sheetRect = sheet.getBoundingClientRect();
    const slipWidth = Math.min(544, Math.max(260, sheetRect.width - 32));
    const slipHeight = slipEl.offsetHeight > 0 ? slipEl.offsetHeight : 220;

    if (anchorEl === null) {
      setCoords({
        left: Math.round((sheetRect.width - slipWidth) / 2),
        top: 24,
        width: slipWidth,
        tickX: Math.round(slipWidth / 2),
        placedAbove: false,
      });
      return;
    }

    const spanRect = getLastLineAnchorRect(anchorEl);
    const topBarBottom = document.querySelector(".top-bar")?.getBoundingClientRect().bottom ?? 48;
    const spaceBelow = window.innerHeight - spanRect.bottom;
    const spaceAbove = spanRect.top - topBarBottom;
    const shouldFlip =
      spaceBelow < Math.min(280, window.innerHeight * 0.36) && spaceAbove > spaceBelow;

    const top = shouldFlip
      ? Math.round(spanRect.top - sheetRect.top - slipHeight - 8)
      : Math.round(spanRect.bottom - sheetRect.top + 6);

    const spanRightInSheet = spanRect.right - sheetRect.left;
    const rawLeft = spanRightInSheet - slipWidth + 16;
    const left = Math.round(Math.max(16, Math.min(sheetRect.width - slipWidth - 16, rawLeft)));
    const spanCenterInSheet = (spanRect.left + spanRect.right) / 2 - sheetRect.left;
    const tickX = Math.round(Math.max(20, Math.min(slipWidth - 20, spanCenterInSheet - left)));

    setCoords({ left, top, width: slipWidth, tickX, placedAbove: shouldFlip });
  }, [anchorIdx, cit, clearSpanHighlight, isOpen, par, sr]);

  useLayoutEffect(() => {
    if (!isOpen) {
      clearSpanHighlight();
      setSlipAnchorEl(null);
      setSlipOverlapCitIds([]);
      setCoords(null);
      return;
    }
    recomputePosition();
    const rafId = requestAnimationFrame(recomputePosition);
    return () => {
      cancelAnimationFrame(rafId);
    };
  }, [
    isOpen,
    activeKey,
    activeCitTab,
    activeParTab,
    activeSrTab,
    isExcerptExpanded,
    recomputePosition,
    clearSpanHighlight,
  ]);

  // Mobile: scroll origin span into top fifth when slip opens, and attach swipe-to-dismiss
  useEffect(() => {
    if (!isOpen || !isMobileViewport) return;
    const anchorEl = activeSpanRef.current;
    if (anchorEl !== null) {
      const rect = anchorEl.getBoundingClientRect();
      const targetTop = Math.round(window.innerHeight * 0.2);
      if (rect.top < 64 || rect.top > window.innerHeight * 0.45) {
        window.scrollBy({
          top: rect.top - targetTop,
          behavior: "smooth",
        });
      }
    }
    const slipEl = slipRef.current;
    if (slipEl === null) return;
    const swipe = attachBottomSheetSwipe(slipEl, {
      scrollEl: slipEl.querySelector<HTMLElement>("[data-slip-scroll]"),
      handleSelector: "[data-slip-header]",
      onDismiss: () => {
        actions.closeDrawerByNav?.();
      },
    });
    return () => {
      swipe?.destroy();
    };
  }, [actions, isMobileViewport, isOpen, activeKey]);

  // Reposition on window resize
  useEffect(() => {
    if (!isOpen) return;
    const onWinResize = (): void => {
      recomputePosition();
    };
    window.addEventListener("resize", onWinResize, { passive: true });
    return () => {
      window.removeEventListener("resize", onWinResize);
    };
  }, [isOpen, recomputePosition]);

  // Citation derived data
  const normAnchorIdx =
    cit !== null && (anchorIdx ?? 0) > 0 && cit.extra_anchors?.[(anchorIdx ?? 0) - 1]
      ? (anchorIdx ?? 0)
      : 0;
  const activeExtra =
    cit !== null && normAnchorIdx > 0 ? cit.extra_anchors?.[normAnchorIdx - 1] : undefined;
  const rawExcerpt =
    cit !== null
      ? (normAnchorIdx > 0 && activeExtra?.excerpt_he ? activeExtra.excerpt_he : cit.canonical_excerpt_he) ?? ""
      : "";
  const activeQuoteSpans =
    cit !== null ? (normAnchorIdx > 0 ? activeExtra?.quote_spans : cit.quote_spans) : undefined;
  const activeDiyukSpan =
    cit !== null && !(normAnchorIdx > 0 && activeExtra?.excerpt_he)
      ? cit.diyuk_check?.diyuk_span
      : null;

  const isUnavail = cit !== null && isSourceTextUnavailable(cit);
  const unres =
    cit !== null
      ? (cit.unresolved_source_id !== undefined && cit.unresolved_source_id !== ""
          ? unresolvedById[cit.unresolved_source_id]
          : undefined) ??
        unresolvedByCitId[cit.citation_id] ??
        null
      : null;

  const otherAppearances = useMemo(() => {
    if (cit?.sefaria_ref === undefined || cit.sefaria_ref === "") return [];
    return (sourcesByRef[cit.sefaria_ref] ?? []).filter((a) => a.maamar_id !== currentMaamarId);
  }, [sourcesByRef, cit, currentMaamarId]);

  const motifEntry =
    cit?.motif_id !== undefined && cit.motif_id !== ""
      ? collectiveMotifsById[cit.motif_id]
      : undefined;

  const mergedAdditionalWitnesses = useMemo(() => {
    if (cit === null) return [];
    const inlineWitnesses = cit.collective_witnesses ?? [];
    const indexByRef = new Map<string, CollectiveMotifWitness>();
    for (const w of motifEntry?.witnesses ?? []) {
      if (w.sefaria_ref) indexByRef.set(w.sefaria_ref, w);
    }
    return inlineWitnesses.map((cw) => {
      const idxW = cw.sefaria_ref ? indexByRef.get(cw.sefaria_ref) : undefined;
      const mergedQuoteSpans = idxW?.quote_spans ?? cw.quote_spans;
      return {
        ...idxW,
        ...cw,
        canonical_excerpt_he: idxW?.canonical_excerpt_he || cw.canonical_excerpt_he || "",
        ...(mergedQuoteSpans !== undefined ? { quote_spans: mergedQuoteSpans } : {}),
      };
    });
  }, [cit, motifEntry]);

  const motifCrossOccs = useMemo(() => {
    if (cit === null) return [];
    return (motifEntry?.occurrences ?? []).filter(
      (occ) => !(occ.maamar_id === currentMaamarId && occ.citation_id === cit.citation_id),
    );
  }, [cit, currentMaamarId, motifEntry]);

  const relatedParallels = useMemo(() => {
    if (cit === null || currentMaamar === null) return [];
    const cRef = cit.sefaria_ref ?? "";
    return (currentMaamar.parallels ?? []).filter(
      (p) =>
        (cRef !== "" && (p.shared_anchors ?? []).includes(cRef)) || p.seg_index === cit.seg_index,
    );
  }, [cit, currentMaamar]);

  const handleTabListKeyDown = useCallback((e: KeyboardEvent<HTMLDivElement>): void => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const tabs = Array.from(
      e.currentTarget.querySelectorAll<HTMLButtonElement>('button[role="tab"]'),
    );
    if (tabs.length < 2) return;
    const idx = tabs.findIndex((btn) => btn === document.activeElement);
    if (idx < 0) return;
    e.preventDefault();
    const step =
      (document.dir === "ltr" || getComputedStyle(e.currentTarget).direction === "ltr")
        ? e.key === "ArrowRight"
          ? 1
          : -1
        : e.key === "ArrowLeft"
          ? 1
          : -1;
    const nextBtn = tabs[(idx + step + tabs.length) % tabs.length];
    nextBtn?.focus();
    nextBtn?.click();
  }, []);

  if (!isOpen) return null;

  const overlapIds = cit !== null ? getSlipOverlapCitIds() : [];
  const overlapIdx = cit !== null ? overlapIds.indexOf(cit.citation_id) : -1;

  const stepOverlapCitation = (delta: number): void => {
    if (cit === null || currentMaamar === null || overlapIds.length < 2) return;
    const cur = overlapIds.indexOf(cit.citation_id);
    const nextId = overlapIds[(cur + delta + overlapIds.length) % overlapIds.length];
    if (nextId === undefined) return;
    const targetIdx = (currentMaamar.citations ?? []).findIndex((c) => c.citation_id === nextId);
    if (targetIdx < 0) return;
    const url = actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
      seg: currentMaamar.citations?.[targetIdx]?.seg_index ?? null,
      footnote: String(targetIdx + 1),
    });
    if (url !== undefined) actions.navigate?.(url);
  };

  // Title string preserving accessible dialog name patterns
  let dialogTitle = "";
  if (cit !== null) {
    const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);
    dialogTitle = isUnavail ? dict.drawerUnavailTitle(refUi) : dict.drawerCitTitle(refUi);
  } else if (par !== null) {
    dialogTitle = dict.drawerParTitle(seferTitleUi(par.target_work.sefer_he));
  } else if (sr !== null) {
    dialogTitle = dict.selfRefDrawerTitle(sr.display_ref_he ?? sr.target_unit_ref ?? "");
  }

  const slipCls = [
    styles["slip"] ?? "",
    "no-print",
    coords?.placedAbove === true ? (styles["placedAbove"] ?? "") : "",
    isUnavail ? (styles["isUnavailable"] ?? "") : "",
  ]
    .filter(Boolean)
    .join(" ");

  const inlineStyle: Record<string, string> | undefined =
    !isMobileViewport && coords !== null
      ? {
          left: `${String(coords.left)}px`,
          top: `${String(coords.top)}px`,
          width: `${String(coords.width)}px`,
          "--tick-x": `${String(coords.tickX)}px`,
        }
      : undefined;

  const renderCitationSlip = (c: Citation): ReactNode => {
    const refUi = formatRefUi(c.sefaria_ref, c.display_ref_he);
    const sealStatus = getCitationSealStatus(c);
    const primaryUrl = safeHttpUrl(c.source_url ?? c.sefaria_url);
    const prov = c.source_provider ?? "sefaria";
    const extTooltip =
      prov === "sefaria"
        ? dict.openFullChapterSefaria.replace(/\s*↗$/, "")
        : dict.openSourceOnProvider(providerLabelUi(uiLang, prov)).replace(/\s*↗$/, "");
    const extShortLabel =
      prov === "sefaria"
        ? dict.slipOpenSefariaShort
        : dict.slipOpenSourceShort(providerLabelUi(uiLang, prov));
    const allCitations = currentMaamar?.citations ?? [];
    const currentCitIdx = allCitations.findIndex((item) => item.citation_id === c.citation_id);

    const auditId = c.verification?.audit_id ?? "";
    const audit = auditId !== "" ? auditsById[auditId] : undefined;
    const overlapPct = Math.round((audit?.deterministic_checks?.ngram_jaccard_overlap ?? 0) * 100);

    const witnessCount =
      mergedAdditionalWitnesses.length + (c.quoted_in_witnesses?.length ?? 0);
    const expoundersCount = c.expounding_sources?.length ?? 0;
    const parallelsCount = relatedParallels.length;
    const inSeferCount = otherAppearances.length + motifCrossOccs.length;

    const tabs: { readonly id: CitTabId; readonly label: string }[] = [];
    if (witnessCount > 0) tabs.push({ id: "witnesses", label: dict.slipTabWitnesses(witnessCount) });
    if (expoundersCount > 0) {
      tabs.push({ id: "expounders", label: dict.slipTabExpounders(expoundersCount) });
    }
    if (parallelsCount > 0) {
      tabs.push({ id: "parallels", label: dict.slipTabParallels(parallelsCount) });
    }
    if (inSeferCount > 0) tabs.push({ id: "insefer", label: dict.slipTabInSefer(inSeferCount) });
    if (isUnavail) tabs.push({ id: "search", label: dict.slipTabSearch });
    tabs.push({ id: "verify", label: dict.slipTabVerification });

    const firstVia = c.cited_via?.[0];
    const viaHref =
      firstVia !== undefined ? actions.findChainTargetHref?.(firstVia) ?? null : null;

    const longExcerpt = rawExcerpt.length > 420;
    const searchLinks =
      unres?.search_links && unres.search_links.length > 0
        ? unres.search_links
        : fallbackSearchLinksForCit(c);
    const leads = unres?.candidate_leads ?? [];

    return (
      <>
        <div className={styles["header"] ?? ""} data-slip-header="1" dir={dir}>
          <div className={styles["sourceLead"] ?? ""}>
            <h3 id="citation-slip-title" className={styles["title"] ?? ""} dir="rtl">
              <VerificationSeal status={sealStatus} size={14} />
              <span className="sr-only">{dialogTitle}</span>
              <span aria-hidden="true">{refUi}</span>
            </h3>
            {firstVia !== undefined && (
              viaHref !== null ? (
                <a className={styles["chainCrumb"] ?? ""} href={viaHref} dir="rtl">
                  ({firstVia.display_he ?? firstVia.sefaria_ref ?? ""})
                </a>
              ) : (
                <span className={styles["chainCrumb"] ?? ""} dir="rtl">
                  ({firstVia.display_he ?? firstVia.sefaria_ref ?? ""})
                </span>
              )
            )}
          </div>

          <div className={styles["headerActions"] ?? ""}>
            {primaryUrl !== "" && (
              <a
                className={styles["headerBtn"] ?? ""}
                href={primaryUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={extTooltip}
                aria-label={extTooltip}
              >
                <span>{extShortLabel}</span>
                <ExternalLinkIcon size={14} />
              </a>
            )}

            <button
              type="button"
              className={styles["headerBtn"] ?? ""}
              title={dict.closeAria}
              aria-label={dict.closeAria}
              onClick={() => actions.closeDrawerByNav?.()}
            >
              <CloseIcon size={14} />
            </button>
          </div>
        </div>

        {overlapIds.length > 1 && overlapIdx >= 0 && (
          <div className={styles["overlapBar"] ?? ""} dir={dir}>
            <span>{dict.slipOverlapLabel(overlapIdx + 1, overlapIds.length)}</span>
            <div className={styles["overlapBarActions"] ?? ""}>
              <button
                type="button"
                className={styles["navBtn"] ?? ""}
                title={dict.slipPrevOverlap}
                aria-label={dict.slipPrevOverlap}
                onClick={() => { stepOverlapCitation(-1); }}
              >
                <ChevronStartIcon size={14} />
                <span>{dict.slipPrevBtn}</span>
              </button>
              <button
                type="button"
                className={styles["navBtn"] ?? ""}
                title={dict.slipNextOverlap}
                aria-label={dict.slipNextOverlap}
                onClick={() => { stepOverlapCitation(1); }}
              >
                <span>{dict.slipNextBtn}</span>
                <ChevronEndIcon size={14} />
              </button>
            </div>
          </div>
        )}

        <div className={styles["scrollArea"] ?? ""} data-slip-scroll="1">
          <div className={styles["layerOne"] ?? ""} dir="rtl">
            {isUnavail ? (
              <div className={styles["unavailableNote"] ?? ""} dir={dir}>
                <div className={styles["unavailableLead"] ?? ""}>{dict.slipUnavailableNote}</div>
                <div>
                  {isEn
                    ? unres?.unavailability_detail_en ?? dict.unavailFallbackDetail
                    : unres?.unavailability_detail_he ?? dict.unavailFallbackDetail}
                </div>
              </div>
            ) : (
              <>
                <div
                  className={`${styles["excerptWrap"] ?? ""}${longExcerpt && !isExcerptExpanded ? ` ${styles["isClamped"] ?? ""}` : ""}`}
                >
                  <HighlightedExcerpt
                    text={rawExcerpt}
                    quoteSpans={activeQuoteSpans}
                    diyukSpan={activeDiyukSpan}
                  />
                </div>
                {longExcerpt && (
                  <button
                    type="button"
                    className={styles["expandBtn"] ?? ""}
                    dir={dir}
                    onClick={() => {
                      setTabState((prev) => ({
                        key: activeKey,
                        citTab: prev.key === activeKey ? prev.citTab : null,
                        parTab: null,
                        srTab: null,
                        expanded: !(prev.key === activeKey && prev.expanded),
                      }));
                    }}
                  >
                    {isExcerptExpanded ? dict.slipShowLess : dict.slipShowMore}
                  </button>
                )}
              </>
            )}
          </div>

          <div
            className={styles["tabBar"] ?? ""}
            role="tablist"
            aria-label={dict.drawerAria}
            dir={dir}
            onKeyDown={handleTabListKeyDown}
          >
            {tabs.map((t) => {
              const selected = activeCitTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  className={`${styles["tabBtn"] ?? ""}${selected ? ` ${styles["active"] ?? ""}` : ""}`}
                  onClick={() => {
                    setTabState((prev) => ({
                      key: activeKey,
                      citTab: prev.key === activeKey && prev.citTab === t.id ? null : t.id,
                      parTab: null,
                      srTab: null,
                      expanded: prev.key === activeKey && prev.expanded,
                    }));
                  }}
                >
                  {t.label}
                </button>
              );
            })}
          </div>

          {activeCitTab !== null && (
            <div className={styles["layerTwo"] ?? ""} dir={dir} role="tabpanel">
              {activeCitTab === "witnesses" && (
                <>
                  {mergedAdditionalWitnesses.map((w, idx) => {
                    const wRefUi = formatRefUi(w.sefaria_ref, w.display_ref_he);
                    const relKey = w.relation_to_primary ?? "";
                    const relLbl =
                      relKey !== "" && relKey in dict.motifRelations
                        ? dict.motifRelations[relKey as keyof typeof dict.motifRelations]
                        : relKey;
                    const wUrl = safeHttpUrl(w.source_url ?? w.sefaria_url);
                    const wExcerpt = w.canonical_excerpt_he;
                    return (
                      <div key={`${wRefUi}-${String(idx)}`} className={styles["row"] ?? ""}>
                        <div className={styles["rowHead"] ?? ""}>
                          <span className={styles["rowRef"] ?? ""} dir="rtl">
                            {wRefUi}
                          </span>
                          <span className={styles["rowMeta"] ?? ""}>
                            {[
                              w.era_year !== undefined && w.era_year !== 0 ? String(w.era_year) : "",
                              relLbl,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        </div>
                        {w.note_he !== undefined && w.note_he !== "" && (
                          <div className={styles["rowNote"] ?? ""} dir="rtl">
                            {w.note_he}
                          </div>
                        )}
                        {wExcerpt !== "" && (
                          <details className={styles["detailsBlock"] ?? ""}>
                            <summary>{dict.showExcerptLabel}</summary>
                            <div className={styles["detailsExcerpt"] ?? ""} dir="rtl">
                              <HighlightedExcerpt text={wExcerpt} quoteSpans={w.quote_spans} />
                            </div>
                          </details>
                        )}
                        {wUrl !== "" && (
                          <div>
                            <a
                              className={styles["rowLink"] ?? ""}
                              href={wUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              {dict.openInSefaria.replace(/\s*↗$/, "")}{" "}
                              <ExternalLinkIcon size={12} />
                            </a>
                          </div>
                        )}
                      </div>
                    );
                  })}
                  {(c.quoted_in_witnesses ?? []).map((qw, idx) => (
                    <div key={`${qw.sefaria_ref}-${String(idx)}`} className={styles["row"] ?? ""}>
                      <div className={styles["rowRef"] ?? ""} dir="rtl">
                        {qw.display_he}
                      </div>
                      {qw.relationship_note_he !== "" && (
                        <div className={styles["rowNote"] ?? ""} dir="rtl">
                          {qw.relationship_note_he}
                        </div>
                      )}
                    </div>
                  ))}
                </>
              )}

              {activeCitTab === "expounders" &&
                (c.expounding_sources ?? []).map((exp, idx) => {
                  const eUrl = safeHttpUrl(exp.sefaria_url);
                  const badge =
                    exp.relationship_tier === "primary_expounder"
                      ? dict.expounderPrimaryBadge
                      : dict.expounderParallelBadge;
                  return (
                    <div key={`${exp.sefaria_ref}-${String(idx)}`} className={styles["row"] ?? ""}>
                      <div className={styles["rowHead"] ?? ""}>
                        <span className={styles["rowRef"] ?? ""} dir="rtl">
                          {exp.display_he}
                        </span>
                        <span className={styles["rowMeta"] ?? ""}>
                          {[badge, exp.angle_label_he].filter(Boolean).join(" · ")}
                        </span>
                      </div>
                      {exp.one_line_note_he !== "" && (
                        <div className={styles["rowNote"] ?? ""} dir="rtl">
                          {exp.one_line_note_he}
                        </div>
                      )}
                      {exp.excerpt_he !== "" && (
                        <details className={styles["detailsBlock"] ?? ""}>
                          <summary>{dict.showExcerptLabel}</summary>
                          <div className={styles["detailsExcerpt"] ?? ""} dir="rtl">
                            {exp.excerpt_he}
                          </div>
                        </details>
                      )}
                      {eUrl !== "" && (
                        <div>
                          <a
                            className={styles["rowLink"] ?? ""}
                            href={eUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {dict.openInSefaria.replace(/\s*↗$/, "")}{" "}
                            <ExternalLinkIcon size={12} />
                          </a>
                        </div>
                      )}
                    </div>
                  );
                })}

              {activeCitTab === "parallels" &&
                relatedParallels.map((p) => {
                  const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
                  const slbl = streamLabelUi(uiLang, p.target_work);
                  const href =
                    currentMaamar !== null
                      ? actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
                          seg: p.seg_index,
                          parallel: p.parallel_id,
                        }) ?? `#`
                      : "#";
                  return (
                    <div key={p.parallel_id} className={styles["row"] ?? ""}>
                      <div className={styles["rowHead"] ?? ""}>
                        <a className={styles["rowLink"] ?? ""} href={href} dir="rtl">
                          {pRefUi}
                        </a>
                        <span className={styles["rowMeta"] ?? ""}>{slbl}</span>
                      </div>
                      {(p.one_line_note_he ?? p.guiding_question_he ?? "") !== "" && (
                        <div className={styles["rowNote"] ?? ""} dir="rtl">
                          {p.one_line_note_he ?? p.guiding_question_he}
                        </div>
                      )}
                    </div>
                  );
                })}

              {activeCitTab === "insefer" && (
                <>
                  {otherAppearances.map((a, idx) => {
                    const te = tocById[a.maamar_id];
                    const secLbl = te
                      ? sectionTitleUi(uiLang, te.section_id ?? "", a.section_title_he ?? "")
                      : a.section_title_he ?? "";
                    const yrLbl = yearDisplayUi(uiLang, a.year_he ?? "", te?.year_numeric);
                    const href =
                      actions.buildMaamarUrl?.(a.maamar_id, { seg: a.seg_index }) ??
                      `/maamar/${encodeURIComponent(a.maamar_id)}/${String(a.seg_index)}`;
                    return (
                      <div
                        key={`${a.maamar_id}-${String(a.seg_index)}-${String(idx)}`}
                        className={styles["row"] ?? ""}
                      >
                        <div className={styles["rowHead"] ?? ""}>
                          <a className={styles["rowLink"] ?? ""} href={href} dir="rtl">
                            {a.maamar_header_he}
                          </a>
                          <span className={styles["rowMeta"] ?? ""}>
                            {[secLbl, yrLbl, a.angle_label_he ?? ""].filter(Boolean).join(" · ")}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                  {motifCrossOccs.map((occ, idx) => {
                    const te = tocById[occ.maamar_id];
                    const secLbl = te
                      ? sectionTitleUi(uiLang, te.section_id ?? "", occ.section_title_he)
                      : occ.section_title_he;
                    const yrLbl = yearDisplayUi(
                      uiLang,
                      occ.year_he,
                      occ.year_numeric ?? te?.year_numeric,
                    );
                    const href =
                      actions.buildMaamarUrl?.(occ.maamar_id, {
                        seg: occ.seg_index,
                        footnote: occ.citation_id ?? null,
                      }) ?? `/maamar/${encodeURIComponent(occ.maamar_id)}/${String(occ.seg_index)}`;
                    return (
                      <div
                        key={`${occ.maamar_id}-${String(occ.seg_index)}-m-${String(idx)}`}
                        className={styles["row"] ?? ""}
                      >
                        <div className={styles["rowHead"] ?? ""}>
                          <a className={styles["rowLink"] ?? ""} href={href} dir="rtl">
                            {occ.maamar_header_he}
                          </a>
                          <span className={styles["rowMeta"] ?? ""}>
                            {secLbl} · {yrLbl}
                          </span>
                        </div>
                        {occ.cue_he !== undefined && occ.cue_he !== "" && (
                          <div className={styles["rowNote"] ?? ""} dir="rtl">
                            {occ.cue_he}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </>
              )}

              {activeCitTab === "search" && (
                <>
                  {unres !== null && (
                    <div className={styles["row"] ?? ""}>
                      {unres.work_title_he !== undefined && unres.work_title_he !== "" && (
                        <div className={styles["rowNote"] ?? ""} dir="rtl">
                          <span className={styles["groupLabel"] ?? ""}>{dict.unavailMetaWork} </span>
                          <span>{unres.work_title_he}</span>
                        </div>
                      )}
                      {unres.unresolved_id !== "" && (
                        <div className={styles["rowNote"] ?? ""}>
                          <span className={styles["groupLabel"] ?? ""}>{dict.unavailMetaCatalogId} </span>
                          <code dir="ltr">{unres.unresolved_id}</code>
                        </div>
                      )}
                      {(unres.checked_providers?.length ?? 0) > 0 && (
                        <div className={styles["rowNote"] ?? ""}>
                          <span className={styles["groupLabel"] ?? ""}>
                            {dict.unavailProvidersLabel}{" "}
                          </span>
                          <span>
                            {(unres.checked_providers ?? [])
                              .map((cp) => providerLabelUi(uiLang, cp.provider))
                              .join(" · ")}
                          </span>
                        </div>
                      )}
                    </div>
                  )}
                  {searchLinks.length > 0 && (
                    <div className={styles["row"] ?? ""}>
                      <div className={styles["groupLabel"] ?? ""}>{dict.unavailSearchLabel}</div>
                      <div className={styles["searchLinks"] ?? ""}>
                        {searchLinks.map((sl) => {
                          const sUrl = safeHttpUrl(sl.url);
                          if (sUrl === "") return null;
                          const lbl = isEn
                            ? sl.label_en || sl.label_he
                            : sl.label_he || sl.label_en;
                          return (
                            <a
                              key={`${sl.provider}-${sUrl}`}
                              className={styles["rowLink"] ?? ""}
                              href={sUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              {lbl} <ExternalLinkIcon size={12} />
                            </a>
                          );
                        })}
                      </div>
                    </div>
                  )}
                  {leads.length > 0 && (
                    <div className={styles["row"] ?? ""}>
                      <details className={styles["detailsBlock"] ?? ""}>
                        <summary>{dict.unavailLeadsToggle(leads.length)}</summary>
                        <div style={{ marginTop: "6px" }}>
                          {leads.map((ld, idx) => {
                            const lUrl = safeHttpUrl(ld.url);
                            const pct = Math.round((ld.overlap ?? 0) * 100);
                            const leadRef = ld.ref ?? ld.ref_he ?? "";
                            return (
                              <div key={`${leadRef}-${String(idx)}`} style={{ marginBottom: "6px" }}>
                                <span className={styles["rowMeta"] ?? ""}>
                                  {providerLabelUi(uiLang, ld.provider)} · {String(pct)}%{" "}
                                </span>
                                {lUrl !== "" ? (
                                  <a
                                    className={styles["rowLink"] ?? ""}
                                    href={lUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                  >
                                    {leadRef}
                                  </a>
                                ) : (
                                  <span>{leadRef}</span>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </details>
                    </div>
                  )}
                </>
              )}

              {activeCitTab === "verify" && (
                <>
                  <div className={styles["verifyStatusLine"] ?? ""}>
                    <VerificationSeal status={sealStatus} size={14} />
                    <span>
                      {sealStatus === "unavailable"
                        ? dict.slipUnavailableNote
                        : sealStatus === "unconfirmed"
                          ? dict.slipUnconfirmedNote
                          : c.verification?.method === "deterministic_ngram"
                            ? dict.slipVerifiedDeterministic(overlapPct)
                            : dict.slipVerifiedBlind}
                    </span>
                  </div>

                  {c.source_anchor?.exact_text !== undefined &&
                    c.source_anchor.exact_text !== "" && (
                      <div className={styles["row"] ?? ""}>
                        <span className={styles["groupLabel"] ?? ""}>
                          {dict.quoteInSmLabel(intToGematria(c.seg_index))}{" "}
                        </span>
                        <span dir="rtl">{c.source_anchor.exact_text}</span>
                      </div>
                    )}

                  {c.attribution_note_he !== undefined && c.attribution_note_he !== "" && (
                    <div className={styles["row"] ?? ""}>
                      <span className={styles["groupLabel"] ?? ""}>
                        {dict.identifiedSourcePrefix}
                      </span>
                      <span dir="rtl">{c.attribution_note_he}</span>
                    </div>
                  )}

                  {c.diyuk_check?.has_verbal_diyuk === true && (
                    <div className={styles["row"] ?? ""}>
                      <span dir="rtl">
                        {dict.verbalDiyukBadge(c.diyuk_check.diyuk_phrase_he ?? "")}
                      </span>
                    </div>
                  )}

                  {c.diyuk_check?.girsa_variant_note_he !== undefined &&
                    c.diyuk_check.girsa_variant_note_he !== "" && (
                      <div className={styles["row"] ?? ""}>
                        <span className={styles["groupLabel"] ?? ""}>
                          {dict.girsaBannerPrefix}
                        </span>
                        <span dir="rtl">{c.diyuk_check.girsa_variant_note_he}</span>
                      </div>
                    )}

                  {((c.cited_via?.length ?? 0) > 0 || (c.chain_children?.length ?? 0) > 0) && (
                    <div className={styles["row"] ?? ""}>
                      <ChainChips citation={c} uiLang={uiLang} interactive />
                    </div>
                  )}

                  <SourceLicenseBar item={c} uiLang={uiLang} compact />

                  {audit?.blind_agent_evaluation?.independent_target_claim_he !== undefined &&
                    audit.blind_agent_evaluation.independent_target_claim_he !== "" && (
                      <div className={styles["row"] ?? ""}>
                        <span className={styles["groupLabel"] ?? ""}>
                          {dict.auditIndepSummary}
                        </span>
                        <span dir="rtl">
                          {audit.blind_agent_evaluation.independent_target_claim_he}
                        </span>
                      </div>
                    )}

                  <div className={styles["verifyActions"] ?? ""}>
                    {auditId !== "" && actions.buildAuditUrl !== undefined ? (
                      <a
                        className={styles["rowLink"] ?? ""}
                        href={actions.buildAuditUrl(auditId)}
                      >
                        {dict.slipFullAuditLink}
                      </a>
                    ) : (
                      <span />
                    )}
                    <button
                      type="button"
                      className="subtle-btn"
                      data-report-drawer="citation"
                      onClick={() => actions.openMistakeReportFromDrawer?.()}
                    >
                      <FlagIcon size={13} />
                      {dict.reportMistakeItemBtn}
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>

        <div className={styles["navFooter"] ?? ""} dir={dir}>
          <button
            type="button"
            className={styles["navBtn"] ?? ""}
            title={dict.prevCitTitle}
            aria-label={dict.prevCitTitle}
            onClick={() => actions.stepCitationInDrawer?.(-1)}
          >
            <ChevronStartIcon size={14} />
            <span>{dict.slipPrevBtn}</span>
          </button>
          {currentCitIdx >= 0 && allCitations.length > 0 && (
            <span className={styles["navCounter"] ?? ""}>
              {dict.slipCitCounter(currentCitIdx + 1, allCitations.length)}
            </span>
          )}
          <button
            type="button"
            className={styles["navBtn"] ?? ""}
            title={dict.nextCitTitle}
            aria-label={dict.nextCitTitle}
            onClick={() => actions.stepCitationInDrawer?.(1)}
          >
            <span>{dict.slipNextBtn}</span>
            <ChevronEndIcon size={14} />
          </button>
        </div>
      </>
    );
  };

  const renderParallelSlip = (p: Parallel): ReactNode => {
    const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
    const seferUi = seferTitleUi(p.target_work.sefer_he);
    const authorUi = authorNameUi(uiLang, p.target_work.author_he ?? "");
    const streamLbl = streamLabelUi(uiLang, p.target_work);
    const extHref = safeHttpUrl(p.sefaria_url ?? p.source_url);
    const targetMid =
      p.target_maamar_id !== undefined &&
      p.target_maamar_id !== "" &&
      tocById[p.target_maamar_id] !== undefined
        ? p.target_maamar_id
        : null;
    const internalHref =
      targetMid !== null
        ? actions.buildMaamarUrl?.(targetMid) ?? `/maamar/${encodeURIComponent(targetMid)}`
        : "";
    const auditId = p.verification?.audit_id ?? "";
    const auditHref =
      auditId !== "" && actions.buildAuditUrl !== undefined ? actions.buildAuditUrl(auditId) : "";
    const blindTotal = p.verification?.blind_scores?.total;

    return (
      <>
        <div className={styles["header"] ?? ""} data-slip-header="1" dir={dir}>
          <div className={styles["sourceLead"] ?? ""}>
            <h3 id="citation-slip-title" className={styles["title"] ?? ""} dir="rtl">
              <VerificationSeal status="blind" size={14} />
              <span className="sr-only">{dialogTitle}</span>
              <span aria-hidden="true">{pRefUi}</span>
            </h3>
            <span className={styles["subMeta"] ?? ""}>
              {[streamLbl, authorUi].filter(Boolean).join(" · ")}
            </span>
          </div>
          <div className={styles["headerActions"] ?? ""}>
            {extHref !== "" && (
              <a
                className={styles["headerBtn"] ?? ""}
                href={extHref}
                target="_blank"
                rel="noopener noreferrer"
                title={dict.openSeferInSefaria(seferUi).replace(/\s*↗$/, "")}
                aria-label={dict.openSeferInSefaria(seferUi).replace(/\s*↗$/, "")}
              >
                <span>{dict.slipOpenSefariaShort}</span>
                <ExternalLinkIcon size={14} />
              </a>
            )}
            <button
              type="button"
              className={styles["headerBtn"] ?? ""}
              title={dict.closeAria}
              aria-label={dict.closeAria}
              onClick={() => actions.closeDrawerByNav?.()}
            >
              <CloseIcon size={15} />
            </button>
          </div>
        </div>

        <div className={styles["scrollArea"] ?? ""} data-slip-scroll="1">
          <div className={styles["layerOne"] ?? ""} dir="rtl">
            {p.guiding_question_he !== undefined && p.guiding_question_he !== "" && (
              <div className={styles["guidingQuestion"] ?? ""}>{p.guiding_question_he}</div>
            )}
            <div className={styles["excerptWrap"] ?? ""}>
              {p.target_excerpt_he ?? ""}
            </div>
            {internalHref !== "" && (
              <div className={styles["primaryLinkRow"] ?? ""} dir={dir}>
                <a className={styles["inlineActionLink"] ?? ""} href={internalHref}>
                  {dict.openInternalMaamar.replace(/\s*[←→]$/, "")}
                </a>
              </div>
            )}
          </div>

          <div
            className={styles["tabBar"] ?? ""}
            role="tablist"
            aria-label={dict.drawerAria}
            dir={dir}
            onKeyDown={handleTabListKeyDown}
          >
            {(
              [
                ["biur", dict.slipTabBiur],
                ["verify", dict.slipTabVerification],
              ] as const
            ).map(([id, label]) => {
              const selected = activeParTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  className={`${styles["tabBtn"] ?? ""}${selected ? ` ${styles["active"] ?? ""}` : ""}`}
                  onClick={() => {
                    setTabState((prev) => ({
                      key: activeKey,
                      citTab: null,
                      parTab: prev.key === activeKey && prev.parTab === id ? null : id,
                      srTab: null,
                      expanded: false,
                    }));
                  }}
                >
                  {label}
                </button>
              );
            })}
          </div>

          {activeParTab !== null && (
            <div className={styles["layerTwo"] ?? ""} dir={dir} role="tabpanel">
              {activeParTab === "biur" && (
                <div className={styles["rowNote"] ?? ""} dir="rtl">
                  <strong>{p.dibur_hamatchil_he ?? ""}</strong>
                  {p.dibur_hamatchil_he ? " — " : ""}
                  {p.footnote_he ?? ""}
                </div>
              )}
              {activeParTab === "verify" && (
                <>
                  <div className={styles["verifyStatusLine"] ?? ""}>
                    <VerificationSeal status="blind" size={14} />
                    <span>
                      {blindTotal !== undefined
                        ? `${dict.slipVerifiedBlind} (${String(blindTotal)}/10)`
                        : dict.slipVerifiedBlind}
                    </span>
                  </div>
                  {(p.shared_anchors?.length ?? 0) > 0 && (
                    <div className={styles["row"] ?? ""}>
                      <span className={styles["groupLabel"] ?? ""}>
                        {dict.sharedAnchorsPrefix}
                      </span>
                      <span>{(p.shared_anchors ?? []).join(" · ")}</span>
                    </div>
                  )}
                  <SourceLicenseBar item={p} uiLang={uiLang} compact />
                  <div className={styles["verifyActions"] ?? ""}>
                    {auditHref !== "" ? (
                      <a className={styles["rowLink"] ?? ""} href={auditHref} data-par-audit={auditId}>
                        {dict.slipFullAuditLink}
                      </a>
                    ) : (
                      <span />
                    )}
                    <button
                      type="button"
                      className="subtle-btn"
                      data-report-drawer="parallel"
                      onClick={() => actions.openMistakeReportFromDrawer?.()}
                    >
                      <FlagIcon size={13} />
                      {dict.reportMistakeItemBtn}
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </>
    );
  };

  const renderSelfRefSlip = (sRef: SelfRef): ReactNode => {
    const resolvedTarget = srCachedTarget ?? srQueriedTarget;
    const targetSegIdx =
      sRef.target_seg_index !== undefined && sRef.target_seg_index > 0
        ? sRef.target_seg_index
        : 1;
    const targetSegG = intToGematria(targetSegIdx);
    const internalHref =
      srTargetMid !== null
        ? actions.buildMaamarUrl?.(srTargetMid, { seg: targetSegIdx }) ??
          `/maamar/${encodeURIComponent(srTargetMid)}/${String(targetSegIdx)}`
        : "";
    const summaryText =
      resolvedTarget?.mavo?.summary_he ?? srTargetToc?.one_line_summary_he ?? "";
    const targetSegStep =
      resolvedTarget?.segments.find((s) => s.seg_index === targetSegIdx)?.step_he ?? "";
    const extUrl = safeHttpUrl(sRef.sefaria_url);
    const shared = sRef.shared_source_refs ?? [];

    return (
      <>
        <div className={styles["header"] ?? ""} data-slip-header="1" dir={dir}>
          <div className={styles["sourceLead"] ?? ""}>
            <h3 id="citation-slip-title" className={styles["title"] ?? ""} dir="rtl">
              <VerificationSeal status="blind" size={14} />
              <span className="sr-only">{dialogTitle}</span>
              <span aria-hidden="true">
                {srTargetToc?.header_he ?? sRef.display_ref_he ?? ""}
              </span>
            </h3>
            {srTargetToc !== undefined && (
              <span className={styles["subMeta"] ?? ""} dir="rtl">
                {[srTargetToc.section_title_he, srTargetToc.year_he].filter(Boolean).join(" · ")}
              </span>
            )}
          </div>
          <div className={styles["headerActions"] ?? ""}>
            {extUrl !== "" && (
              <a
                className={styles["headerBtn"] ?? ""}
                href={extUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={dict.selfRefOpenSefaria.replace(/\s*↗$/, "")}
                aria-label={dict.selfRefOpenSefaria.replace(/\s*↗$/, "")}
              >
                <span>{dict.slipOpenSefariaShort}</span>
                <ExternalLinkIcon size={14} />
              </a>
            )}
            <button
              type="button"
              className={styles["headerBtn"] ?? ""}
              title={dict.closeAria}
              aria-label={dict.closeAria}
              onClick={() => actions.closeDrawerByNav?.()}
            >
              <CloseIcon size={15} />
            </button>
          </div>
        </div>

        <div className={styles["scrollArea"] ?? ""} data-slip-scroll="1">
          <div className={styles["layerOne"] ?? ""} dir="rtl">
            <div className={styles["excerptWrap"] ?? ""}>
              {summaryText !== "" ? summaryText : sRef.target_excerpt_he ?? ""}
            </div>
            {internalHref !== "" && (
              <div className={styles["primaryLinkRow"] ?? ""} dir={dir}>
                <a className={styles["inlineActionLink"] ?? ""} href={internalHref}>
                  {dict.selfRefOpenParagraph(targetSegG, targetSegIdx)}
                </a>
              </div>
            )}
          </div>

          <div
            className={styles["tabBar"] ?? ""}
            role="tablist"
            aria-label={dict.drawerAria}
            dir={dir}
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeSrTab === "context"}
              className={`${styles["tabBtn"] ?? ""}${activeSrTab === "context" ? ` ${styles["active"] ?? ""}` : ""}`}
              onClick={() => {
                setTabState((prev) => ({
                  key: activeKey,
                  citTab: null,
                  parTab: null,
                  srTab: prev.key === activeKey && prev.srTab === "context" ? null : "context",
                  expanded: false,
                }));
              }}
            >
              {dict.slipTabContext}
            </button>
          </div>

          {activeSrTab === "context" && (
            <div className={styles["layerTwo"] ?? ""} dir={dir} role="tabpanel">
              {targetSegStep !== "" && (
                <div className={styles["row"] ?? ""}>
                  <span className={styles["groupLabel"] ?? ""}>
                    {dict.selfRefTargetParagraphStepLabel(targetSegG, targetSegIdx)}
                  </span>
                  <span className={styles["rowNote"] ?? ""} dir="rtl">
                    {targetSegStep}
                  </span>
                </div>
              )}
              {shared.length > 0 && (
                <div className={styles["row"] ?? ""}>
                  <span className={styles["groupLabel"] ?? ""}>
                    {dict.selfRefSharedSourcesLabel}
                  </span>
                  <span>{shared.join(" · ")}</span>
                </div>
              )}
              <div className={styles["verifyActions"] ?? ""}>
                <span />
                <button
                  type="button"
                  className="subtle-btn"
                  data-report-drawer="selfref"
                  onClick={() => actions.openMistakeReportFromDrawer?.()}
                >
                  <FlagIcon size={13} />
                  {dict.reportMistakeItemBtn}
                </button>
              </div>
            </div>
          )}
        </div>
      </>
    );
  };

  return (
    <aside
      id="citation-slip"
      ref={slipRef}
      className={slipCls}
      role="dialog"
      aria-modal={isMobileViewport ? "true" : "false"}
      aria-labelledby="citation-slip-title"
      style={inlineStyle}
    >
      <div className={styles["grabber"] ?? ""} aria-hidden="true" />
      {cit !== null
        ? renderCitationSlip(cit)
        : par !== null
          ? renderParallelSlip(par)
          : sr !== null
            ? renderSelfRefSlip(sr)
            : null}
    </aside>
  );
});
