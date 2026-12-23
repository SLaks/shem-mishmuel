import { useQuery } from "@tanstack/react-query";
import {
  memo,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import {
  hasDataModule,
  maamarQueryOptions,
  sourcesIndexQueryOptions,
  sourcesManifestQueryOptions,
  sourcesShardQueryOptions,
} from "../../data/queries.ts";
import {
  formatHebrewYearDisplay,
  getUiDir,
  getUiStrings,
  providerLabelUi,
} from "../../i18n/strings.ts";
import {
  findSharedGraphBridgesBetweenMaamarim,
  getPopupGraphContext,
  isTopicPageNodeId,
} from "../../lib/graphNodeDetail.ts";
import type { CompiledGraphIndex } from "../../lib/graphQuery.ts";
import { resolveMasterIdForText } from "../../lib/masterLookup.ts";
import {
  lookupSourceLocus,
  resolveSourceShardForRef,
  type SourcesManifestLookupDoc,
} from "../../lib/sourceSnippetLookup.ts";
import {
  pushTransientPopupPopHandler,
  unregisterTransientPopupPopHandler,
} from "../../reader/popoverStore.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { EntitySnippetItem } from "../../state/entityPopupStore.ts";
import type {
  CompassDirection,
  GraphDocument,
  Maamar,
  SourcesDocument,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import {
  intToGematria,
  normalizeExternalUrl,
  truncateAtWordBoundary,
} from "../../utils/format.ts";
import { getCitationSealStatus } from "../../utils/sealStatus.ts";
import { HighlightedExcerpt } from "./HighlightedExcerpt.tsx";
import {
  ArrowEndIcon,
  CloseIcon,
  ExternalLinkIcon,
  SearchIcon,
  VerificationSeal,
} from "./Icons.tsx";
import { MasterNameButton } from "./MasterNameButton.tsx";

export interface EntitySnippetPopupProps {
  readonly item: EntitySnippetItem;
  readonly anchorEl: HTMLElement | null;
  /**
   * When provided (e.g. inside `#compass-ego-graph`), positions `absolute` inside
   * that container; when `null`, portals to `document.body` and positions `fixed`
   * against the viewport.
   */
  readonly containerEl?: HTMLElement | null | undefined;
  readonly currentMaamar?: Maamar | null | undefined;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly compiledTopology?: CompiledGraphIndex | null | undefined;
  readonly graphDoc?: GraphDocument | null | undefined;
  readonly uiLang: UiLang;
  readonly popupId?: string | undefined;
  readonly zIndex?: number | undefined;
  readonly isTopmost?: boolean | undefined;
  readonly onClose: () => void;
  readonly onNavigateMaamarViaCompass?:
    | ((maamarId: string, direction: CompassDirection, segIndex?: number | null) => void)
    | undefined;
}

interface PopupCoords {
  readonly left: number;
  readonly top: number;
  readonly placedAbove: boolean;
}

const DEFAULT_SOURCES_MANIFEST_PATH = "data/indexes/sources_manifest.json";

export const EntitySnippetPopup = memo(function EntitySnippetPopup({
  item,
  anchorEl,
  containerEl = null,
  currentMaamar = null,
  tocById,
  compiledTopology = null,
  graphDoc = null,
  uiLang,
  popupId = "entity-snippet-popup",
  zIndex,
  isTopmost = true,
  onClose,
  onNavigateMaamarViaCompass,
}: EntitySnippetPopupProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();
  const popupRef = useRef<HTMLElement | null>(null);
  const [coords, setCoords] = useState<PopupCoords>({
    left: 16,
    top: 72,
    placedAbove: false,
  });

  const isPortaled = containerEl === null;
  const titleId = `${popupId}-title`;

  const closeAndRestoreFocus = (): void => {
    onClose();
    anchorEl?.focus({ preventScroll: true });
  };

  // Register LIFO Escape handler so Escape pops this popup before underlying slips/Compass
  useEffect(() => {
    pushTransientPopupPopHandler(popupId, () => {
      onClose();
      anchorEl?.focus({ preventScroll: true });
      return true;
    });
    return () => {
      unregisterTransientPopupPopHandler(popupId);
    };
  }, [anchorEl, onClose, popupId]);

  // Dismiss on outside click (ignoring clicks when another popup is stacked above us)
  useEffect(() => {
    const onPointerDown = (e: PointerEvent): void => {
      if (!isTopmost) return;
      const target = e.target as Element | null;
      if (target === null) return;
      if (popupRef.current?.contains(target) === true) return;
      if (anchorEl?.contains(target) === true) return;
      if (
        typeof target.closest === "function" &&
        (target.closest('[data-dynasty-popup-root="1"]') !== null ||
          target.closest(".dynasty-popup-backdrop") !== null) &&
        !isPortaled
      ) {
        return;
      }
      onClose();
    };
    document.addEventListener("pointerdown", onPointerDown, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
    };
  }, [anchorEl, isPortaled, isTopmost, onClose]);

  useEffect(() => {
    popupRef.current?.focus({ preventScroll: true });
  }, [item.id]);

  // Position anchored to trigger chip (absolute in container or fixed in viewport)
  useLayoutEffect(() => {
    const place = (): void => {
      const pop = popupRef.current;
      if (pop === null) return;
      const gap = 8;
      const pad = 12;

      if (!isPortaled && anchorEl !== null) {
        const cRect = containerEl.getBoundingClientRect();
        const aRect = anchorEl.getBoundingClientRect();
        const popW = Math.min(460, Math.max(280, cRect.width - 24));
        const popH = Math.min(420, pop.offsetHeight > 0 ? pop.offsetHeight : 260);
        const anchorCenterX = aRect.left - cRect.left + aRect.width / 2;
        const left = Math.max(
          pad,
          Math.min(cRect.width - popW - pad, anchorCenterX - popW / 2),
        );
        const spaceBelow = window.innerHeight - aRect.bottom - 16;
        const spaceAbove = aRect.top - 72;
        const placedAbove = spaceBelow < Math.min(popH, 240) && spaceAbove > spaceBelow;
        const top = placedAbove
          ? Math.max(8, aRect.top - cRect.top - popH - gap)
          : aRect.bottom - cRect.top + gap;
        setCoords({ left: Math.round(left), top: Math.round(top), placedAbove });
        return;
      }

      const popW = Math.min(460, Math.max(280, window.innerWidth - 24));
      const popH = Math.min(460, pop.offsetHeight > 0 ? pop.offsetHeight : 260);
      const topBarBottom =
        document.querySelector(".top-bar")?.getBoundingClientRect().bottom ?? 52;
      const topSafe = Math.max(12, topBarBottom + 8);

      if (anchorEl?.isConnected !== true) {
        setCoords({
          left: Math.round((window.innerWidth - popW) / 2),
          top: Math.round(Math.max(topSafe, (window.innerHeight - popH) / 2)),
          placedAbove: false,
        });
        return;
      }

      const aRect = anchorEl.getBoundingClientRect();
      const anchorCenterX = aRect.left + aRect.width / 2;
      const left = Math.max(
        pad,
        Math.min(window.innerWidth - popW - pad, anchorCenterX - popW / 2),
      );
      const spaceBelow = window.innerHeight - aRect.bottom - pad;
      const spaceAbove = aRect.top - topSafe;
      const placedAbove = spaceBelow < Math.min(popH, 260) && spaceAbove > spaceBelow;
      let top = placedAbove
        ? aRect.top - popH - gap
        : aRect.bottom + gap;
      top = Math.max(topSafe, Math.min(window.innerHeight - popH - pad, top));
      setCoords({ left: Math.round(left), top: Math.round(top), placedAbove });
    };

    place();
    window.addEventListener("resize", place);
    if (isPortaled) {
      window.addEventListener("scroll", place, true);
    }
    const pop = popupRef.current;
    const ro = pop !== null ? new ResizeObserver(place) : null;
    if (ro !== null && pop !== null) ro.observe(pop);
    return () => {
      window.removeEventListener("resize", place);
      if (isPortaled) {
        window.removeEventListener("scroll", place, true);
      }
      ro?.disconnect();
    };
  }, [anchorEl, containerEl, isPortaled, item.id]);

  const isMaamar = item.nodeKind === "Maamar" || (item.targetMaamarId !== undefined && item.targetMaamarId !== "");
  const targetMaamarId = item.targetMaamarId ?? "";
  const targetEntry = isMaamar && targetMaamarId !== "" ? tocById[targetMaamarId] : undefined;
  const targetShardPath = targetEntry?.shard_path ?? "";
  const shouldFetchTarget =
    isMaamar && targetShardPath !== "" && hasDataModule(targetShardPath);

  // Lazy-load target maamar shard via raw queryOptions (zero self-deadlock)
  const { data: targetMaamar, isLoading: targetLoading } = useQuery({
    ...maamarQueryOptions(targetMaamarId || "none", targetShardPath || "none"),
    enabled: shouldFetchTarget,
  });

  const matchedCitation = useMemo(() => {
    if (currentMaamar === null) return undefined;
    const list = currentMaamar.citations ?? [];
    if (item.matchedCitationId !== undefined && item.matchedCitationId !== "") {
      return list.find((c) => c.citation_id === item.matchedCitationId);
    }
    if (item.sefariaRef !== undefined && item.sefariaRef !== "") {
      return list.find((c) => c.sefaria_ref === item.sefariaRef);
    }
    return undefined;
  }, [currentMaamar, item.matchedCitationId, item.sefariaRef]);

  const hasDirectSourceExcerpt =
    (item.fragmentHe ?? "").trim() !== "" ||
    (matchedCitation?.canonical_excerpt_he ?? "").trim() !== "";
  const shouldFetchSourcesIndex =
    !isMaamar &&
    !hasDirectSourceExcerpt &&
    (item.sefariaRef ?? "").trim() !== "" &&
    hasDataModule(DEFAULT_SOURCES_MANIFEST_PATH);

  const { data: sourcesManifestDoc, isLoading: manifestLoading } = useQuery({
    ...sourcesManifestQueryOptions<SourcesManifestLookupDoc>(DEFAULT_SOURCES_MANIFEST_PATH),
    enabled: shouldFetchSourcesIndex,
  });

  const targetedSourceShard = useMemo(
    () =>
      shouldFetchSourcesIndex
        ? resolveSourceShardForRef(sourcesManifestDoc, item.sefariaRef)
        : null,
    [item.sefariaRef, shouldFetchSourcesIndex, sourcesManifestDoc],
  );

  const canLoadTargetedShard =
    targetedSourceShard !== null && hasDataModule(targetedSourceShard.shardPath);

  const { data: targetedSourcesDoc, isLoading: targetedShardLoading } = useQuery({
    ...sourcesShardQueryOptions<SourcesDocument>(
      targetedSourceShard?.corpusId ?? "none",
      targetedSourceShard?.shardPath ?? "none",
    ),
    enabled: shouldFetchSourcesIndex && canLoadTargetedShard,
  });

  const { data: fallbackSourcesDoc, isLoading: fallbackSourcesLoading } = useQuery({
    ...sourcesIndexQueryOptions(),
    enabled:
      shouldFetchSourcesIndex &&
      sourcesManifestDoc !== undefined &&
      !canLoadTargetedShard,
  });

  const sourcesDoc = targetedSourcesDoc ?? fallbackSourcesDoc;
  const sourcesLoading =
    manifestLoading || targetedShardLoading || fallbackSourcesLoading;

  const matchedSourceLocus = useMemo(
    () => (shouldFetchSourcesIndex ? lookupSourceLocus(sourcesDoc, item.sefariaRef) : undefined),
    [item.sefariaRef, shouldFetchSourcesIndex, sourcesDoc],
  );

  // Fallback for external expounders: lazy-load the linked maamar shard to read expounding_sources[].excerpt_he
  const expCtx = item.expounderContext;
  const expMaamarEntry = expCtx !== undefined ? tocById[expCtx.maamarId] : undefined;
  const expShardPath = expMaamarEntry?.shard_path ?? "";
  const needsExpounderShard =
    !isMaamar &&
    expCtx !== undefined &&
    !hasDirectSourceExcerpt &&
    (matchedSourceLocus?.canonical_snippet_he ?? "").trim() === "" &&
    expShardPath !== "" &&
    hasDataModule(expShardPath);

  const { data: expMaamarDoc, isLoading: expLoading } = useQuery({
    ...maamarQueryOptions(expCtx?.maamarId ?? "none", expShardPath || "none"),
    enabled: needsExpounderShard,
  });

  const expounderExcerptHe = useMemo(() => {
    if (expCtx === undefined || expMaamarDoc === undefined) return undefined;
    for (const cit of expMaamarDoc.citations ?? []) {
      if (expCtx.citationId !== undefined && expCtx.citationId !== "" && cit.citation_id !== expCtx.citationId) {
        continue;
      }
      const match = (cit.expounding_sources ?? []).find(
        (es) => es.sefaria_ref === expCtx.expounderRef && es.excerpt_he.trim() !== "",
      );
      if (match !== undefined) {
        return truncateAtWordBoundary(match.excerpt_he.trim(), 320);
      }
    }
    return undefined;
  }, [expCtx, expMaamarDoc]);

  const currentMaamarId = currentMaamar?.maamar_id ?? "";
  const graphContext = useMemo(
    () => getPopupGraphContext(compiledTopology, item.id, currentMaamarId, tocById),
    [compiledTopology, currentMaamarId, item.id, tocById],
  );

  const sharedBridges = useMemo(
    () =>
      isMaamar && currentMaamarId !== ""
        ? findSharedGraphBridgesBetweenMaamarim(
            compiledTopology,
            currentMaamarId,
            targetMaamarId,
            6,
          )
        : [],
    [compiledTopology, currentMaamarId, isMaamar, targetMaamarId],
  );

  const expounderAngles = useMemo(() => {
    if (item.nodeKind !== "CanonicalSource" || graphDoc === null || !item.sefariaRef) {
      return [];
    }
    const found = (graphDoc.citation_expounder_graph ?? []).find(
      (e) => e.base_ref === item.sefariaRef,
    );
    return found?.angles.slice(0, 3) ?? [];
  }, [graphDoc, item.nodeKind, item.sefariaRef]);

  const targetFragmentHe = useMemo(() => {
    if (!isMaamar || targetMaamar === undefined) return undefined;
    if (
      item.targetSegIndex !== undefined &&
      item.targetSegIndex !== null &&
      item.targetSegIndex > 0
    ) {
      const seg = targetMaamar.segments.find((s) => s.seg_index === item.targetSegIndex);
      if (seg !== undefined) {
        const text = (seg.source_nikud || seg.source_raw).trim();
        if (text !== "") return truncateAtWordBoundary(text, 300);
      }
    }
    const yesod = targetMaamar.mavo?.core_yesod?.statement_he.trim();
    if (yesod) return truncateAtWordBoundary(yesod, 300);
    const summary = targetMaamar.mavo?.summary_he.trim();
    if (summary) return truncateAtWordBoundary(summary, 300);
    const firstSeg = targetMaamar.segments.find(
      (s) => s.discourse_role !== "year_header" && s.source_raw.trim().length > 20,
    );
    if (firstSeg !== undefined) {
      return truncateAtWordBoundary(firstSeg.source_nikud ?? firstSeg.source_raw, 300);
    }
    return undefined;
  }, [isMaamar, item.targetSegIndex, targetMaamar]);

  const effectiveFragment = isMaamar
    ? (targetFragmentHe ?? item.fragmentHe)
    : ((item.fragmentHe ?? "").trim() ||
        (matchedCitation?.canonical_excerpt_he ?? "").trim() ||
        (matchedSourceLocus?.canonical_snippet_he ?? "").trim() ||
        expounderExcerptHe ||
        undefined);

  const effectiveQuoteSpans =
    item.quoteSpans ??
    (matchedCitation !== undefined && !item.fragmentHe ? matchedCitation.quote_spans : undefined);

  const isLoadingSnippet =
    (isMaamar && targetLoading && effectiveFragment === undefined) ||
    (!isMaamar &&
      effectiveFragment === undefined &&
      ((shouldFetchSourcesIndex && sourcesLoading) || (needsExpounderShard && expLoading)));

  const effectiveProvider = item.provider ?? matchedSourceLocus?.source_provider;
  const externalUrl = normalizeExternalUrl(
    item.externalUrl ?? matchedSourceLocus?.source_url ?? matchedSourceLocus?.sefaria_url,
  );
  const segNum = item.targetSegIndex ?? null;
  const segLabel =
    segNum !== null && segNum > 0
      ? uiLang === "en"
        ? `seg. ${String(segNum)}`
        : `אות ${intToGematria(segNum)}`
      : "";

  const currentSegJumpHref =
    currentMaamarId !== "" && segNum !== null && segNum > 0 && !isMaamar
      ? (actions.buildMaamarUrl?.(currentMaamarId, { seg: segNum }) ??
        `/maamar/${currentMaamarId}/${String(segNum)}`)
      : null;

  const fullFootnoteHref =
    currentMaamarId !== "" && item.matchedCitationId !== undefined
      ? (actions.buildMaamarUrl?.(currentMaamarId, {
          footnote: item.matchedCitationId,
        }) ?? null)
      : currentMaamarId !== "" && item.matchedParallelId !== undefined
        ? (actions.buildMaamarUrl?.(currentMaamarId, {
            parallel: item.matchedParallelId,
          }) ?? null)
        : currentMaamarId !== "" && item.matchedSelfRefId !== undefined
          ? (actions.buildMaamarUrl?.(currentMaamarId, {
              selfRef: item.matchedSelfRefId,
            }) ?? null)
          : null;

  const targetFullSourceHref = isMaamar
    ? (item.internalHref ??
        actions.buildMaamarUrl?.(targetMaamarId, { seg: segNum }) ??
        `/maamar/${targetMaamarId}${segNum !== null && segNum > 0 ? `/${String(segNum)}` : ""}`)
    : (item.internalHref ?? null);

  const sourcesSearchHref =
    actions.buildSourcesUrl?.("all", item.labelHe) ??
    `/sources?q=${encodeURIComponent(item.labelHe)}`;

  const sefariaSearchHref = `https://www.sefaria.org/search?q=${encodeURIComponent(item.labelHe)}`;

  const edgeLabel =
    item.badgeLabel ?? dict.compassPopupEdgeLabel(item.edgeKindName ?? item.edgeKind);
  const navDirection: CompassDirection =
    item.quadrant === "right"
      ? "right"
      : item.quadrant === "left"
        ? "left"
        : item.quadrant === "top"
          ? "top"
          : "bottom";

  const authorName = item.authorNameHe ?? "";
  const hasAuthorMaster =
    authorName !== "" && resolveMasterIdForText(authorName) !== null;

  const primaryIsSourcesSearch =
    externalUrl === "" &&
    (item.isUnavailable === true ||
      (effectiveProvider !== undefined && effectiveProvider !== "sefaria"));

  const popupNode = (
    <aside
      ref={popupRef}
      id={popupId}
      role="dialog"
      aria-labelledby={titleId}
      data-entity-popup-root="1"
      tabIndex={-1}
      className={`compass-node-popup${isPortaled ? " is-portaled" : ""}${coords.placedAbove ? " is-above" : ""}${item.isUnavailable === true ? " is-unavailable" : ""}`}
      style={{
        left: `${String(coords.left)}px`,
        top: `${String(coords.top)}px`,
        ...(zIndex !== undefined ? { zIndex } : {}),
      }}
      dir={dir}
    >
      <header className="compass-popup-header" dir={dir}>
        <div className="compass-popup-title-wrap">
          <div className="compass-popup-badges" dir={dir}>
            <span className="compass-popup-edge-pill">{edgeLabel}</span>
            {matchedCitation !== undefined && (
              <VerificationSeal status={getCitationSealStatus(matchedCitation)} size={13} />
            )}
            {effectiveProvider !== undefined &&
              effectiveProvider !== "sefaria" &&
              effectiveProvider !== "unavailable" && (
                <span className="heara-provider-tag">
                  {providerLabelUi(uiLang, effectiveProvider)}
                </span>
              )}
            {graphContext.df > 1 && (
              <span className="compass-popup-degree">
                {dict.compassPopupGraphDegree(graphContext.df)}
              </span>
            )}
          </div>
          <h4 id={titleId} className="compass-popup-title" dir="rtl">
            {item.labelHe}
          </h4>
          {(item.subLabelHe !== undefined && item.subLabelHe !== "") || hasAuthorMaster ? (
            <div className="compass-popup-sub" dir={dir}>
              {item.subLabelHe !== undefined && item.subLabelHe !== "" && (
                <span dir="auto">{item.subLabelHe}</span>
              )}
              {hasAuthorMaster && (
                <>
                  {item.subLabelHe !== undefined && item.subLabelHe !== "" ? " · " : ""}
                  <MasterNameButton
                    text={authorName}
                    uiLang={uiLang}
                    dir="rtl"
                  />
                </>
              )}
            </div>
          ) : null}
        </div>
        <button
          type="button"
          className="seg-tool-btn compass-popup-close"
          aria-label={dict.closeAria}
          title={dict.closeAria}
          onClick={closeAndRestoreFocus}
        >
          <CloseIcon size={14} />
        </button>
      </header>

      <div className="compass-popup-body" dir={dir}>
        {isLoadingSnippet ? (
          <div className="compass-popup-loading" dir={dir}>
            {dict.compassPopupLoadingTarget}
          </div>
        ) : effectiveFragment !== undefined && effectiveFragment !== "" ? (
          <blockquote className="compass-popup-excerpt" dir="rtl">
            {effectiveQuoteSpans !== undefined && effectiveQuoteSpans.length > 0 ? (
              <HighlightedExcerpt
                text={effectiveFragment}
                quoteSpans={effectiveQuoteSpans}
              />
            ) : (
              effectiveFragment
            )}
          </blockquote>
        ) : (
          <p className="compass-popup-empty" dir={dir}>
            {item.isUnavailable === true
              ? dict.compassPopupUnavailableNote
              : dict.compassPopupNoFragment}
          </p>
        )}

        {item.biurNoteHe !== undefined && item.biurNoteHe !== "" && (
          <p className="compass-popup-note" dir="auto">
            {item.biurNoteHe}
          </p>
        )}

        {expounderAngles.length > 0 && (
          <div className="compass-popup-section" dir={dir}>
            <div className="compass-popup-section-label">
              {dict.compassPopupRelatedConcepts}
            </div>
            <ul className="compass-popup-mini-list" dir="rtl">
              {expounderAngles.map((ang) => {
                const angNodeId = `angle:${item.sefariaRef ?? ""}#${ang.angle_id}`;
                const href =
                  actions.buildTopicNodeUrl?.(
                    angNodeId,
                    currentMaamarId !== "" ? currentMaamarId : null,
                  ) ??
                  `/topics/node?id=${encodeURIComponent(angNodeId)}${currentMaamarId !== "" ? `&from=${encodeURIComponent(currentMaamarId)}` : ""}`;
                return (
                  <li key={ang.angle_id}>
                    <a
                      className="compass-popup-mini-link"
                      href={href}
                      dir="rtl"
                      onClick={onClose}
                    >
                      {ang.angle_label_he}
                    </a>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {isMaamar && sharedBridges.length > 0 && (
          <div className="compass-popup-section" dir={dir}>
            <div className="compass-popup-section-label">
              {dict.compassPopupSharedBridges}
            </div>
            <div className="compass-popup-chip-row" dir="rtl">
              {sharedBridges.map((br) => {
                if (isTopicPageNodeId(br.nodeId, br.kind)) {
                  const href =
                    actions.buildTopicNodeUrl?.(
                      br.nodeId,
                      currentMaamarId !== "" ? currentMaamarId : null,
                    ) ??
                    `/topics/node?id=${encodeURIComponent(br.nodeId)}${currentMaamarId !== "" ? `&from=${encodeURIComponent(currentMaamarId)}` : ""}`;
                  return (
                    <a
                      key={br.nodeId}
                      className="occ-chip filter-chip-btn"
                      href={href}
                      dir="rtl"
                      onClick={onClose}
                    >
                      {br.labelHe}
                    </a>
                  );
                }
                const brExt = normalizeExternalUrl(br.externalUrl);
                if (brExt !== "") {
                  return (
                    <a
                      key={br.nodeId}
                      className="occ-chip filter-chip-btn"
                      href={brExt}
                      target="_blank"
                      rel="noopener noreferrer"
                      dir="rtl"
                    >
                      {br.labelHe} <ExternalLinkIcon size={10} />
                    </a>
                  );
                }
                return (
                  <a
                    key={br.nodeId}
                    className="occ-chip filter-chip-btn"
                    href={
                      actions.buildSourcesUrl?.("all", br.labelHe) ??
                      `/sources?q=${encodeURIComponent(br.labelHe)}`
                    }
                    dir="rtl"
                    onClick={onClose}
                  >
                    {br.labelHe}
                  </a>
                );
              })}
            </div>
          </div>
        )}

        {!isMaamar && graphContext.connectedDiscourses.length > 0 && (
          <div className="compass-popup-section" dir={dir}>
            <div className="compass-popup-section-label">
              {dict.compassPopupConnectedDiscourses}
            </div>
            <div className="compass-popup-mini-list" dir="rtl">
              {graphContext.connectedDiscourses.slice(0, 4).map((d) => {
                if (onNavigateMaamarViaCompass !== undefined) {
                  return (
                    <button
                      key={d.maamarId}
                      type="button"
                      className="compass-popup-discourse-btn"
                      dir="rtl"
                      onClick={() => {
                        onNavigateMaamarViaCompass(d.maamarId, navDirection, d.segIndex ?? null);
                      }}
                    >
                      <span>{d.headerHe}</span>
                      {d.yearHe !== undefined && (
                        <span className="compass-popup-year">
                          {formatHebrewYearDisplay(d.yearHe)}
                        </span>
                      )}
                    </button>
                  );
                }
                const href =
                  actions.buildMaamarUrl?.(d.maamarId, { seg: d.segIndex ?? null }) ??
                  `/maamar/${d.maamarId}${d.segIndex !== undefined && d.segIndex > 0 ? `/${String(d.segIndex)}` : ""}`;
                return (
                  <a
                    key={d.maamarId}
                    className="compass-popup-discourse-btn"
                    href={href}
                    dir="rtl"
                    onClick={onClose}
                  >
                    <span>{d.headerHe}</span>
                    {d.yearHe !== undefined && (
                      <span className="compass-popup-year">
                        {formatHebrewYearDisplay(d.yearHe)}
                      </span>
                    )}
                  </a>
                );
              })}
            </div>
          </div>
        )}
      </div>

      <footer className="compass-popup-actions" dir={dir}>
        {isMaamar ? (
          <>
            {onNavigateMaamarViaCompass !== undefined ? (
              <>
                <button
                  type="button"
                  className="compass-popup-primary-btn"
                  onClick={() => {
                    onNavigateMaamarViaCompass(targetMaamarId, navDirection, null);
                  }}
                >
                  <span>{dict.compassPopupCenterInCompass}</span>
                  <ArrowEndIcon size={13} className="icon-directional" />
                </button>
                {targetFullSourceHref !== null && (
                  <a className="subtle-btn" href={targetFullSourceHref} onClick={onClose}>
                    {dict.compassPopupOpenFullSource}
                    {segLabel !== "" ? ` (${segLabel})` : ""}
                  </a>
                )}
              </>
            ) : (
              targetFullSourceHref !== null && (
                <a
                  className="compass-popup-primary-btn"
                  href={targetFullSourceHref}
                  onClick={onClose}
                >
                  <span>
                    {dict.compassPopupOpenFullSource}
                    {segLabel !== "" ? ` (${segLabel})` : ""}
                  </span>
                  <ArrowEndIcon size={13} className="icon-directional" />
                </a>
              )
            )}
          </>
        ) : (
          <>
            {externalUrl !== "" ? (
              <a
                className="compass-popup-primary-btn"
                href={externalUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                <span>{dict.compassPopupOpenInSefaria}</span>
                <ExternalLinkIcon size={13} />
              </a>
            ) : item.isUnavailable === true ||
              (effectiveProvider !== undefined && effectiveProvider !== "sefaria") ? (
              <a className="compass-popup-primary-btn" href={sourcesSearchHref} onClick={onClose}>
                <SearchIcon size={13} />
                <span>{dict.compassPopupSearchSources}</span>
              </a>
            ) : (
              <a
                className="compass-popup-primary-btn"
                href={sefariaSearchHref}
                target="_blank"
                rel="noopener noreferrer"
              >
                <SearchIcon size={13} />
                <span>{dict.compassPopupSearchExternal}</span>
              </a>
            )}

            {item.topicPageHref !== undefined && item.topicPageHref !== "" && (
              <a className="subtle-btn" href={item.topicPageHref} onClick={onClose}>
                {dict.graphNodeOpenInGraph}
              </a>
            )}

            {fullFootnoteHref !== null && (
              <a className="subtle-btn" href={fullFootnoteHref} onClick={onClose}>
                {dict.compassPopupOpenFullFootnote}
              </a>
            )}

            {currentSegJumpHref !== null && segLabel !== "" && (
              <a className="subtle-btn" href={currentSegJumpHref} onClick={onClose}>
                {dict.compassPopupJumpToSeg(segLabel)}
              </a>
            )}

            {!primaryIsSourcesSearch && (
              <a className="subtle-btn" href={sourcesSearchHref} onClick={onClose}>
                {dict.compassPopupSearchSources}
              </a>
            )}
          </>
        )}
      </footer>
    </aside>
  );

  return isPortaled && typeof document !== "undefined"
    ? createPortal(popupNode, document.body)
    : popupNode;
});
