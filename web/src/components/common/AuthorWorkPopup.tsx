import { useQuery } from "@tanstack/react-query";
import { memo, useEffect, useMemo, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { eraAndLineageQueryOptions, hasDataModule } from "../../data/queries.ts";
import {
  courtLabelUi,
  getUiDir,
  getUiStrings,
  graphNodeKindLabel,
  sectionTitleUi,
  streamLabelUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import {
  buildAuthorWorkProfile,
  type AuthorWorkPopupTarget,
} from "../../lib/authorWorkLookup.ts";
import type { EraAndLineageDocument } from "../../lib/biureiMusagim.ts";
import type { CompiledGraphIndex } from "../../lib/graphQuery.ts";
import { resolveMasterIdForText } from "../../lib/masterLookup.ts";
import {
  pushTransientPopupPopHandler,
  unregisterTransientPopupPopHandler,
} from "../../reader/popoverStore.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import {
  openAuthorWorkPopup,
  openDynastyMasterPopup,
  openEntitySnippetPopup,
} from "../../state/entityPopupStore.ts";
import type { GraphDocument, TocEntry } from "../../types/corpus.ts";
import { normalizeExternalUrl } from "../../utils/format.ts";
import { handleMaamarChipClick } from "./chipPopupHandlers.ts";
import { CloseIcon, ExternalLinkIcon } from "./Icons.tsx";

export interface AuthorWorkPopupProps {
  readonly target: AuthorWorkPopupTarget;
  readonly anchorEl: HTMLElement | null;
  readonly compiledTopology: CompiledGraphIndex | null;
  readonly graphDoc: GraphDocument | null;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly zIndex?: number | undefined;
  readonly isTopmost?: boolean | undefined;
  readonly onClose: () => void;
}

const POPUP_ID = "author-work-popup";

export const AuthorWorkPopup = memo(function AuthorWorkPopup({
  target,
  anchorEl,
  compiledTopology,
  graphDoc,
  tocById,
  zIndex,
  isTopmost = true,
  onClose,
}: AuthorWorkPopupProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";
  const dialogRef = useRef<HTMLElement | null>(null);

  const profile = useMemo(
    () => buildAuthorWorkProfile(compiledTopology, graphDoc, target),
    [compiledTopology, graphDoc, target],
  );

  const eraPath = manifest?.entrypoints.era_and_lineage ?? "data/indexes/era_and_lineage.json";
  const needsEra = profile.dynastyMasterIds.length > 0 && hasDataModule(eraPath);
  const { data: eraDoc } = useQuery({
    ...eraAndLineageQueryOptions<EraAndLineageDocument>(eraPath),
    enabled: needsEra,
  });

  useEffect(() => {
    pushTransientPopupPopHandler(POPUP_ID, () => {
      onClose();
      anchorEl?.focus({ preventScroll: true });
      return true;
    });
    return () => {
      unregisterTransientPopupPopHandler(POPUP_ID);
    };
  }, [anchorEl, onClose]);

  useEffect(() => {
    dialogRef.current?.focus({ preventScroll: true });
  }, [target.id]);

  const closeAndRestore = (): void => {
    onClose();
    anchorEl?.focus({ preventScroll: true });
  };

  if (typeof document === "undefined") return null;

  const kindLabel = graphNodeKindLabel(dict, profile.kind);
  const sourcesHref =
    actions.buildSourcesUrl?.("all", profile.sourcesIndexQuery) ??
    `/sources?q=${encodeURIComponent(profile.sourcesIndexQuery)}`;
  const sefariaSearchHref = normalizeExternalUrl(
    `https://www.sefaria.org/search?q=${encodeURIComponent(profile.sefariaSearchQuery)}`,
  );
  const yearBadge =
    profile.year !== undefined
      ? profile.year < 0
        ? isEn
          ? `${String(Math.abs(profile.year))} BCE`
          : `${String(Math.abs(profile.year))} לפנה״ס`
        : String(profile.year)
      : "";

  const overlay = (
    <div
      className="dynasty-popup-backdrop"
      style={zIndex !== undefined ? { zIndex } : undefined}
      onPointerDown={(e) => {
        if (!isTopmost) return;
        if (e.target === e.currentTarget) {
          closeAndRestore();
        }
      }}
    >
      <aside
        ref={dialogRef}
        id={POPUP_ID}
        role="dialog"
        aria-modal={isTopmost}
        aria-labelledby="author-work-popup-title"
        data-author-work-popup-root="1"
        tabIndex={-1}
        className="dynasty-inspector dynasty-master-popup"
        dir={dir}
      >
        <div className="dynasty-inspector-head">
          <div>
            <strong
              id="author-work-popup-title"
              className="dynasty-inspector-name"
              dir="rtl"
            >
              {profile.titleHe}
            </strong>
            <div className="dynasty-inspector-meta" dir={dir}>
              {kindLabel}
              {profile.tier !== undefined ? ` · T${String(profile.tier)}` : ""}
              {yearBadge !== "" ? ` · ${yearBadge}` : ""}
            </div>
          </div>

          <div className="dynasty-popup-head-actions">
            <div className="dynasty-inspector-badges">
              {profile.court !== undefined && (
                <span className="occ-chip">{courtLabelUi(uiLang, profile.court)}</span>
              )}
              {profile.stream !== undefined && (
                <span className="occ-chip">
                  {streamLabelUi(uiLang, { intellectual_stream: profile.stream })}
                </span>
              )}
              {profile.df > 0 && (
                <span className="occ-chip">
                  {isEn
                    ? `${String(profile.df)} links in corpus`
                    : `${String(profile.df)} מופעים בגרף`}
                </span>
              )}
            </div>
            <button
              type="button"
              className="seg-tool-btn"
              aria-label={dict.closeAria}
              title={dict.closeAria}
              onClick={closeAndRestore}
            >
              <CloseIcon size={14} />
            </button>
          </div>
        </div>

        {profile.notesHe.length > 0 && (
          <div className="author-work-notes">
            {profile.notesHe.map((note) => (
              <p key={note} className="dynasty-inspector-bio" dir="auto">
                {note}
              </p>
            ))}
          </div>
        )}

        {profile.dynastyMasterIds.length > 0 && (
          <div className="dynasty-works-row">
            <span className="era-block-label">
              {isEn ? "Dynasty Profiles:" : "כרטיסי שושלת:"}
            </span>
            {profile.dynastyMasterIds.map((mid) => {
              const masterObj = eraDoc?.masters.find((m) => m.master_id === mid);
              const lbl = masterObj
                ? isEn
                  ? masterObj.name_en
                  : masterObj.name_he
                : mid.replace(/_/g, " ");
              return (
                <button
                  key={mid}
                  type="button"
                  className="occ-chip filter-chip-btn"
                  data-master-id={mid}
                  dir={masterObj ? (isEn ? "ltr" : "rtl") : "ltr"}
                  onClick={(e) => {
                    openDynastyMasterPopup(mid, e.currentTarget);
                  }}
                >
                  {lbl}
                </button>
              );
            })}
          </div>
        )}

        {profile.linkedAuthors.length > 0 && (
          <div className="dynasty-works-row">
            <span className="era-block-label">
              {isEn ? "Author:" : "מחבר:"}
            </span>
            {profile.linkedAuthors.map((auth) => {
              const masterId = resolveMasterIdForText(auth.labelHe);
              return (
                <button
                  key={auth.nodeId}
                  type="button"
                  className="occ-chip filter-chip-btn"
                  dir="rtl"
                  onClick={(e) => {
                    if (masterId !== null) {
                      openDynastyMasterPopup(masterId, e.currentTarget);
                      return;
                    }
                    openAuthorWorkPopup(
                      {
                        id: `aw:${auth.nodeId}`,
                        kind: auth.kind,
                        nodeId: auth.nodeId,
                        labelHe: auth.labelHe,
                      },
                      anchorEl,
                    );
                  }}
                >
                  {auth.labelHe}
                </button>
              );
            })}
          </div>
        )}

        {profile.linkedWorks.length > 0 && (
          <div className="dynasty-works-row">
            <span className="era-block-label">
              {isEn ? "Works:" : "חיבורים:"}
            </span>
            {profile.linkedWorks.map((wk) => (
              <button
                key={wk.nodeId}
                type="button"
                className="occ-chip filter-chip-btn"
                dir="rtl"
                onClick={() => {
                  openAuthorWorkPopup(
                    {
                      id: `aw:${wk.nodeId}`,
                      kind: wk.kind,
                      nodeId: wk.nodeId.startsWith("work-label:") ? undefined : wk.nodeId,
                      labelHe: wk.labelHe,
                    },
                    anchorEl,
                  );
                }}
              >
                {wk.labelHe}
              </button>
            ))}
          </div>
        )}

        {profile.linkedSources.length > 0 && (
          <div className="dynasty-samples-row">
            <span className="era-block-label">
              {isEn ? "Sources in Corpus:" : "מקורות בקורפוס:"}
            </span>
            <div className="dynasty-sample-links">
              {profile.linkedSources.map((src) => (
                <button
                  key={src.nodeId}
                  type="button"
                  className="subtle-btn"
                  aria-haspopup="dialog"
                  dir="rtl"
                  onClick={(e) => {
                    openEntitySnippetPopup(
                      {
                        id: `aw-src:${src.nodeId}`,
                        labelHe: src.labelHe,
                        edgeKind: "verified",
                        badgeLabel: graphNodeKindLabel(dict, "CanonicalSource"),
                        nodeKind: "CanonicalSource",
                        sefariaRef: src.sefariaRef,
                        externalUrl: src.externalUrl,
                      },
                      e.currentTarget,
                    );
                  }}
                >
                  {src.labelHe}
                </button>
              ))}
            </div>
          </div>
        )}

        {profile.linkedDiscourses.length > 0 && (
          <div className="dynasty-samples-row">
            <span className="era-block-label">
              {isEn ? "Discourses in Corpus:" : "מאמרים מקושרים בקורפוס:"}
            </span>
            <div className="dynasty-sample-links">
              {profile.linkedDiscourses.map((d) => {
                const te = tocById[d.maamarId];
                const href =
                  actions.buildMaamarUrl?.(d.maamarId, {
                    seg: d.segIndex ?? null,
                  }) ?? `/maamar/${encodeURIComponent(d.maamarId)}`;
                const secSlug = te?.section_id ?? d.maamarId.split("-")[0] ?? d.maamarId;
                const secLbl = sectionTitleUi(uiLang, secSlug, te?.section_title_he ?? "");
                const yrLbl =
                  te !== undefined
                    ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                    : "";
                const subMeta = yrLbl !== "" ? `${secLbl} · ${yrLbl}` : secLbl;
                const displayLbl = te?.header_he ?? d.labelHe;
                return (
                  <a
                    key={d.maamarId}
                    className="subtle-btn"
                    href={href}
                    aria-haspopup="dialog"
                    dir="rtl"
                    onClick={(e) => {
                      handleMaamarChipClick(e, {
                        id: `aw-maamar:${d.maamarId}`,
                        maamarId: d.maamarId,
                        labelHe: displayLbl,
                        subLabelHe: subMeta,
                        segIndex: d.segIndex,
                        href,
                      });
                    }}
                  >
                    {displayLbl}
                  </a>
                );
              })}
            </div>
          </div>
        )}

        {profile.linkedAuthors.length === 0 &&
          profile.linkedWorks.length === 0 &&
          profile.linkedSources.length === 0 &&
          profile.linkedDiscourses.length === 0 &&
          profile.dynastyMasterIds.length === 0 &&
          profile.notesHe.length === 0 && (
            <p className="dynasty-inspector-bio" dir={dir}>
              {isEn
                ? "Search this author or work in the Sources Index or Sefaria to explore all passages."
                : "חפשו מחבר או חיבור זה במפתח המקורות או בספריא לעיון בכל המופעים."}
            </p>
          )}

        <div className="dynasty-popup-footer" dir={dir}>
          {sefariaSearchHref !== "" && (
            <a
              className="ext-link"
              href={sefariaSearchHref}
              target="_blank"
              rel="noopener noreferrer"
              dir={dir}
            >
              <span>{dict.compassPopupSearchExternal}</span>
              <ExternalLinkIcon size={11} />
            </a>
          )}
          <a className="subtle-btn" href={sourcesHref} onClick={onClose}>
            {dict.compassPopupSearchSources}
          </a>
        </div>
      </aside>
    </div>
  );

  return createPortal(overlay, document.body);
});
