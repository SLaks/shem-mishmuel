import { useQuery } from "@tanstack/react-query";
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { hasDataModule, maamarQueryOptions } from "../../data/queries.ts";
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
import { registerCompassPopupPopHandler } from "../../reader/popoverStore.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type {
  CompassDirection,
  GraphDocument,
  Maamar,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import {
  intToGematria,
  normalizeExternalUrl,
  truncateAtWordBoundary,
} from "../../utils/format.ts";
import { getCitationSealStatus } from "../../utils/sealStatus.ts";
import {
  ArrowEndIcon,
  CloseIcon,
  ExternalLinkIcon,
  SearchIcon,
  VerificationSeal,
} from "../common/Icons.tsx";
import type { CompassNodeItem } from "./CompassEgoGraph.tsx";

export interface CompassNodePopupProps {
  readonly item: CompassNodeItem;
  readonly anchorEl: HTMLElement | null;
  readonly containerEl: HTMLElement | null;
  readonly currentMaamar: Maamar;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly compiledTopology: CompiledGraphIndex | null;
  readonly graphDoc: GraphDocument | null;
  readonly uiLang: UiLang;
  readonly onClose: () => void;
  readonly onNavigateMaamarViaCompass: (
    maamarId: string,
    direction: CompassDirection,
    segIndex?: number | null,
  ) => void;
}

interface PopupCoords {
  readonly left: number;
  readonly top: number;
  readonly placedAbove: boolean;
}

export const CompassNodePopup = memo(function CompassNodePopup({
  item,
  anchorEl,
  containerEl,
  currentMaamar,
  tocById,
  compiledTopology,
  graphDoc,
  uiLang,
  onClose,
  onNavigateMaamarViaCompass,
}: CompassNodePopupProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();
  const popupRef = useRef<HTMLElement | null>(null);
  const [coords, setCoords] = useState<PopupCoords>({ left: 12, top: 12, placedAbove: false });

  const closeAndRestoreFocus = (): void => {
    onClose();
    anchorEl?.focus({ preventScroll: true });
  };

  // Register Escape pop handler so Escape closes this popup before closing the Compass
  useEffect(() => {
    registerCompassPopupPopHandler(() => {
      onClose();
      anchorEl?.focus({ preventScroll: true });
      return true;
    });
    return () => {
      registerCompassPopupPopHandler(null);
    };
  }, [anchorEl, onClose]);

  // Dismiss on outside click
  useEffect(() => {
    const onPointerDown = (e: PointerEvent): void => {
      const target = e.target as Node | null;
      if (target === null) return;
      if (popupRef.current?.contains(target) === true) return;
      if (anchorEl?.contains(target) === true) return;
      onClose();
    };
    document.addEventListener("pointerdown", onPointerDown, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
    };
  }, [anchorEl, onClose]);

  // Focus popup for keyboard accessibility without scrolling the page away
  useEffect(() => {
    popupRef.current?.focus({ preventScroll: true });
  }, [item.id]);

  // Position anchored to clicked node chip inside container; recompute on resize & content updates
  useLayoutEffect(() => {
    const place = (): void => {
      const pop = popupRef.current;
      if (anchorEl === null || containerEl === null || pop === null) return;
      const cRect = containerEl.getBoundingClientRect();
      const aRect = anchorEl.getBoundingClientRect();
      const popW = Math.min(460, Math.max(280, cRect.width - 24));
      const popH = Math.min(420, pop.offsetHeight > 0 ? pop.offsetHeight : 260);
      const gap = 8;

      const anchorCenterX = aRect.left - cRect.left + aRect.width / 2;
      let left = anchorCenterX - popW / 2;
      left = Math.max(12, Math.min(cRect.width - popW - 12, left));

      const spaceBelow = window.innerHeight - aRect.bottom - 16;
      const spaceAbove = aRect.top - 72;
      const placedAbove = spaceBelow < Math.min(popH, 240) && spaceAbove > spaceBelow;
      const top = placedAbove
        ? Math.max(8, aRect.top - cRect.top - popH - gap)
        : aRect.bottom - cRect.top + gap;

      setCoords({ left: Math.round(left), top: Math.round(top), placedAbove });
    };
    place();
    window.addEventListener("resize", place);
    const pop = popupRef.current;
    const ro = pop !== null ? new ResizeObserver(place) : null;
    if (ro !== null && pop !== null) ro.observe(pop);
    return () => {
      window.removeEventListener("resize", place);
      ro?.disconnect();
    };
  }, [anchorEl, containerEl, item.id]);

  const isMaamar = item.nodeKind === "Maamar" && item.targetMaamarId !== undefined;
  const targetMaamarId = item.targetMaamarId ?? "";
  const targetEntry = isMaamar ? tocById[targetMaamarId] : undefined;
  const targetShardPath = targetEntry?.shard_path ?? "";
  const shouldFetchTarget =
    isMaamar && targetShardPath !== "" && hasDataModule(targetShardPath);

  // Lazy-load target maamar shard via raw queryOptions (zero self-deadlock)
  const { data: targetMaamar, isLoading: targetLoading } = useQuery({
    ...maamarQueryOptions(targetMaamarId || "none", targetShardPath || "none"),
    enabled: shouldFetchTarget,
  });

  const matchedCitation = useMemo(
    () =>
      item.matchedCitationId !== undefined
        ? (currentMaamar.citations ?? []).find(
            (c) => c.citation_id === item.matchedCitationId,
          )
        : undefined,
    [currentMaamar.citations, item.matchedCitationId],
  );

  const graphContext = useMemo(
    () => getPopupGraphContext(compiledTopology, item.id, currentMaamar.maamar_id, tocById),
    [compiledTopology, currentMaamar.maamar_id, item.id, tocById],
  );

  const sharedBridges = useMemo(
    () =>
      isMaamar
        ? findSharedGraphBridgesBetweenMaamarim(
            compiledTopology,
            currentMaamar.maamar_id,
            targetMaamarId,
            6,
          )
        : [],
    [compiledTopology, currentMaamar.maamar_id, isMaamar, targetMaamarId],
  );

  // Pull interpretive angle summaries from graph.json if this is a CanonicalSource
  const expounderAngles = useMemo(() => {
    if (item.nodeKind !== "CanonicalSource" || graphDoc === null || !item.sefariaRef) {
      return [];
    }
    const found = (graphDoc.citation_expounder_graph ?? []).find(
      (e) => e.base_ref === item.sefariaRef,
    );
    return found?.angles.slice(0, 3) ?? [];
  }, [graphDoc, item.nodeKind, item.sefariaRef]);

  // Compute target maamar fragment when loaded
  const targetFragmentHe = useMemo(() => {
    if (!isMaamar || targetMaamar === undefined) return undefined;
    if (item.targetSegIndex !== undefined && item.targetSegIndex !== null && item.targetSegIndex > 0) {
      const seg = targetMaamar.segments.find((s) => s.seg_index === item.targetSegIndex);
      if (seg !== undefined) {
        const text = (seg.source_nikud || seg.source_raw).trim();
        if (text !== "") return truncateAtWordBoundary(text, 280);
      }
    }
    const yesod = targetMaamar.mavo?.core_yesod?.statement_he.trim();
    if (yesod) return truncateAtWordBoundary(yesod, 280);
    const summary = targetMaamar.mavo?.summary_he.trim();
    if (summary) return truncateAtWordBoundary(summary, 280);
    const firstSeg = targetMaamar.segments.find(
      (s) => s.discourse_role !== "year_header" && s.source_raw.trim().length > 20,
    );
    if (firstSeg !== undefined) {
      return truncateAtWordBoundary(firstSeg.source_nikud ?? firstSeg.source_raw, 280);
    }
    return undefined;
  }, [isMaamar, item.targetSegIndex, targetMaamar]);

  const effectiveFragment = isMaamar
    ? (targetFragmentHe ?? item.fragmentHe)
    : item.fragmentHe;

  const externalUrl = normalizeExternalUrl(item.externalUrl);
  const segNum = item.targetSegIndex ?? null;
  const segLabel =
    segNum !== null && segNum > 0
      ? uiLang === "en"
        ? `seg. ${String(segNum)}`
        : `אות ${intToGematria(segNum)}`
      : "";

  const currentSegJumpHref =
    segNum !== null && segNum > 0 && !isMaamar
      ? (actions.buildMaamarUrl?.(currentMaamar.maamar_id, { seg: segNum }) ??
        `/maamar/${currentMaamar.maamar_id}/${String(segNum)}`)
      : null;

  const fullFootnoteHref =
    item.matchedCitationId !== undefined
      ? (actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
          footnote: item.matchedCitationId,
        }) ?? null)
      : item.matchedParallelId !== undefined
        ? (actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
            parallel: item.matchedParallelId,
          }) ?? null)
        : item.matchedSelfRefId !== undefined
          ? (actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
              selfRef: item.matchedSelfRefId,
            }) ?? null)
          : null;

  const targetFullSourceHref = isMaamar
    ? (actions.buildMaamarUrl?.(targetMaamarId, { seg: segNum }) ??
      `/maamar/${targetMaamarId}${segNum !== null && segNum > 0 ? `/${String(segNum)}` : ""}`)
    : null;

  const sourcesSearchHref =
    actions.buildSourcesUrl?.("all", item.labelHe) ??
    `/sources?q=${encodeURIComponent(item.labelHe)}`;

  const sefariaSearchHref = `https://www.sefaria.org/search?q=${encodeURIComponent(item.labelHe)}`;

  const edgeLabel = dict.compassPopupEdgeLabel(item.edgeKindName ?? item.edgeKind);
  const navDirection: CompassDirection =
    item.quadrant === "right"
      ? "right"
      : item.quadrant === "left"
        ? "left"
        : item.quadrant === "top"
          ? "top"
          : "bottom";

  return (
    <aside
      ref={popupRef}
      id="compass-node-popup"
      role="dialog"
      aria-labelledby="compass-node-popup-title"
      tabIndex={-1}
      className={`compass-node-popup${coords.placedAbove ? " is-above" : ""}${item.isUnavailable === true ? " is-unavailable" : ""}`}
      style={{
        left: `${String(coords.left)}px`,
        top: `${String(coords.top)}px`,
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
            {item.provider !== undefined && item.provider !== "sefaria" && item.provider !== "unavailable" && (
              <span className="heara-provider-tag">
                {providerLabelUi(uiLang, item.provider)}
              </span>
            )}
            {graphContext.df > 1 && (
              <span className="compass-popup-degree">
                {dict.compassPopupGraphDegree(graphContext.df)}
              </span>
            )}
          </div>
          <h4 id="compass-node-popup-title" className="compass-popup-title" dir="rtl">
            {item.labelHe}
          </h4>
          {item.subLabelHe !== undefined && item.subLabelHe !== "" && (
            <div className="compass-popup-sub" dir="rtl">
              {item.subLabelHe}
            </div>
          )}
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
        {isMaamar && targetLoading && effectiveFragment === undefined ? (
          <div className="compass-popup-loading" dir={dir}>
            {dict.compassPopupLoadingTarget}
          </div>
        ) : effectiveFragment !== undefined && effectiveFragment !== "" ? (
          <blockquote className="compass-popup-excerpt" dir="rtl">
            {effectiveFragment}
          </blockquote>
        ) : (
          <p className="compass-popup-empty" dir={dir}>
            {item.isUnavailable === true
              ? dict.compassPopupUnavailableNote
              : dict.compassPopupNoFragment}
          </p>
        )}

        {item.biurNoteHe !== undefined && item.biurNoteHe !== "" && (
          <p className="compass-popup-note" dir="rtl">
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
                  actions.buildTopicNodeUrl?.(angNodeId, currentMaamar.maamar_id) ??
                  `/topics/node?id=${encodeURIComponent(angNodeId)}&from=${encodeURIComponent(currentMaamar.maamar_id)}`;
                return (
                  <li key={ang.angle_id}>
                    <a className="compass-popup-mini-link" href={href} dir="rtl">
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
                    actions.buildTopicNodeUrl?.(br.nodeId, currentMaamar.maamar_id) ??
                    `/topics/node?id=${encodeURIComponent(br.nodeId)}&from=${encodeURIComponent(currentMaamar.maamar_id)}`;
                  return (
                    <a key={br.nodeId} className="occ-chip filter-chip-btn" href={href} dir="rtl">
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
                    href={actions.buildSourcesUrl?.("all", br.labelHe) ?? `/sources?q=${encodeURIComponent(br.labelHe)}`}
                    dir="rtl"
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
              {graphContext.connectedDiscourses.slice(0, 4).map((d) => (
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
              ))}
            </div>
          </div>
        )}
      </div>

      <footer className="compass-popup-actions" dir={dir}>
        {isMaamar ? (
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
              <a className="subtle-btn" href={targetFullSourceHref}>
                {dict.compassPopupOpenFullSource}
                {segLabel !== "" ? ` (${segLabel})` : ""}
              </a>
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
              (item.provider !== undefined && item.provider !== "sefaria") ? (
              <a className="compass-popup-primary-btn" href={sourcesSearchHref}>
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

            <a className="subtle-btn" href={sourcesSearchHref}>
              {dict.compassPopupSearchSources}
            </a>
          </>
        )}
      </footer>
    </aside>
  );
});
