import { useQuery } from "@tanstack/react-query";
import { memo, useMemo, type ReactNode } from "react";
import {
  collectiveMotifsQueryOptions,
  graphDetailsQueryOptions,
  graphTopologyQueryOptions,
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
  graphNodeKindLabel,
  sectionTitleUi,
} from "../../i18n/strings.ts";
import { buildGraphNodeDetail } from "../../lib/graphNodeDetail.ts";
import { resolveMasterIdForText } from "../../lib/masterLookup.ts";
import {
  lookupSourceLocus,
  resolveSourceShardForRef,
  type SourcesManifestLookupDoc,
} from "../../lib/sourceSnippetLookup.ts";
import { getCompiledTopology } from "../../reader/engineAdapters.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import {
  openDynastyMasterPopup,
  openEntitySnippetPopup,
} from "../../state/entityPopupStore.ts";
import type { SourcesDocument, UiLang } from "../../types/corpus.ts";
import { intToGematria, normalizeExternalUrl } from "../../utils/format.ts";
import { handleMaamarChipClick } from "../common/chipPopupHandlers.ts";
import { ChevronStartIcon, ExternalLinkIcon } from "../common/Icons.tsx";
import { RelatedConceptsGraph } from "./RelatedConceptsGraph.tsx";

export interface GraphNodeViewProps {
  readonly nodeId: string;
  readonly fromMaamarId: string | null;
}

export const GraphNodeView = memo(function GraphNodeView({
  nodeId,
  fromMaamarId,
}: GraphNodeViewProps): ReactNode {
  const uiLang: UiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const topics = useAppSelector((s) => s.topics);
  const graph = useAppSelector((s) => s.graph);
  const collectiveMotifs = useAppSelector((s) => s.collectiveMotifs);
  const tocById = useAppSelector((s) => s.tocById);
  const actions = getAppBridgeActions();

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const topologyPath =
    manifest?.entrypoints.graph_topology ?? "data/indexes/graph_topology.json";
  const hasTopology = hasDataModule(topologyPath);
  const { data: topologyDoc, isLoading: topoLoading } = useQuery({
    ...graphTopologyQueryOptions(topologyPath),
    enabled: hasTopology,
  });

  const motifsPath =
    manifest?.entrypoints.collective_motifs ?? "data/indexes/collective_motifs.json";
  const hasMotifsFile =
    nodeId.startsWith("motif:") && collectiveMotifs === null && hasDataModule(motifsPath);
  const { data: fetchedMotifs } = useQuery({
    ...collectiveMotifsQueryOptions(motifsPath),
    enabled: hasMotifsFile,
  });

  const originEntry = fromMaamarId !== null ? tocById[fromMaamarId] : undefined;
  const originShardPath = originEntry?.shard_path ?? "";
  const hasOriginShard =
    fromMaamarId !== null &&
    nodeId.startsWith("halacha:") &&
    originShardPath !== "" &&
    hasDataModule(originShardPath);
  const { data: originMaamar } = useQuery({
    ...maamarQueryOptions(fromMaamarId ?? "none", originShardPath || "none"),
    enabled: hasOriginShard,
  });

  const originSectionId = originEntry?.section_id ?? "";
  const graphDetailPattern =
    manifest?.entrypoints.graph_details_pattern ??
    "data/indexes/graph_details/{section_id}.json";
  const sectionGraphPath =
    originSectionId !== ""
      ? graphDetailPattern.replace("{section_id}", originSectionId)
      : "";
  const hasSectionGraph =
    sectionGraphPath !== "" && hasDataModule(sectionGraphPath);
  const { data: sectionGraphDoc } = useQuery({
    ...graphDetailsQueryOptions(originSectionId || "none", sectionGraphPath),
    enabled: hasSectionGraph,
  });

  const effectiveGraph = graph ?? sectionGraphDoc ?? null;
  const effectiveMotifs = collectiveMotifs ?? fetchedMotifs ?? null;

  const detail = useMemo(() => {
    const compiled = getCompiledTopology(topologyDoc);
    return buildGraphNodeDetail({
      nodeId,
      index: compiled,
      topicsDoc: topics,
      graphDoc: effectiveGraph,
      collectiveMotifsDoc: effectiveMotifs,
      tocById,
      originMaamar: originMaamar ?? null,
    });
  }, [effectiveGraph, effectiveMotifs, nodeId, originMaamar, tocById, topologyDoc, topics]);

  // Lazy-load only the targeted category source shard when this node has a Primary Graph Source
  const hasParentSourceRef = (detail.parentSource?.sefariaRef ?? "").trim() !== "";
  const sourcesManifestPath = "data/indexes/sources_manifest.json";
  const hasSourcesManifest = hasDataModule(sourcesManifestPath);
  const { data: sourcesManifestDoc, isLoading: sourcesManifestLoading } = useQuery({
    ...sourcesManifestQueryOptions<SourcesManifestLookupDoc>(sourcesManifestPath),
    enabled: hasParentSourceRef && hasSourcesManifest,
  });
  const targetedParentShard = useMemo(
    () =>
      hasParentSourceRef
        ? resolveSourceShardForRef(sourcesManifestDoc, detail.parentSource?.sefariaRef)
        : null,
    [detail.parentSource?.sefariaRef, hasParentSourceRef, sourcesManifestDoc],
  );
  const canLoadParentShard =
    targetedParentShard !== null && hasDataModule(targetedParentShard.shardPath);
  const { data: targetedParentSourcesDoc, isLoading: parentShardLoading } = useQuery({
    ...sourcesShardQueryOptions<SourcesDocument>(
      targetedParentShard?.corpusId ?? "none",
      targetedParentShard?.shardPath ?? "none",
    ),
    enabled: hasParentSourceRef && hasSourcesManifest && canLoadParentShard,
  });
  const { data: fallbackParentSourcesDoc, isLoading: fallbackParentLoading } = useQuery({
    ...sourcesIndexQueryOptions(),
    enabled:
      hasParentSourceRef &&
      hasSourcesManifest &&
      sourcesManifestDoc !== undefined &&
      !canLoadParentShard,
  });
  const sourcesDoc = targetedParentSourcesDoc ?? fallbackParentSourcesDoc;
  const sourcesLoading =
    sourcesManifestLoading || parentShardLoading || fallbackParentLoading;

  const parentSourceLocus = useMemo(
    () =>
      hasParentSourceRef
        ? lookupSourceLocus(sourcesDoc, detail.parentSource?.sefariaRef)
        : undefined,
    [detail.parentSource?.sefariaRef, hasParentSourceRef, sourcesDoc],
  );

  const parentSnippetHe = (parentSourceLocus?.canonical_snippet_he ?? "").trim();

  const browseHref =
    actions.buildTopicsUrl?.(detail.browseSubtab, detail.browseQuery) ??
    `/topics/${detail.browseSubtab}?q=${encodeURIComponent(detail.browseQuery)}`;
  const allTopicsHref = actions.buildTopicsUrl?.("concepts", "") ?? "/topics";

  const backToOriginHref =
    fromMaamarId !== null
      ? (actions.buildMaamarUrl?.(fromMaamarId) ?? `/maamar/${fromMaamarId}`)
      : null;

  const isLoading = hasTopology && topoLoading && !detail.found;
  const isNotFound = !isLoading && (nodeId.trim() === "" || !detail.found);

  const hasSummary =
    detail.summaryHe !== undefined || detail.halachaBridgeTextHe !== undefined;
  const hasPrimarySource = detail.parentSource !== undefined;
  const hasTopBento = hasSummary && hasPrimarySource;

  const renderPrimarySourceCard = (): ReactNode => {
    if (detail.parentSource === undefined) return null;
    const ps = detail.parentSource;
    const ext = normalizeExternalUrl(
      ps.externalUrl ?? parentSourceLocus?.source_url ?? parentSourceLocus?.sefaria_url,
    );
    return (
      <section className="graph-node-card graph-node-primary-source-card" dir={dir}>
        <h3 className="graph-node-section-title" dir={dir}>
          {dict.graphNodePrimarySourceHeading}
        </h3>
        <div className="graph-node-source-row" dir={dir}>
          <button
            type="button"
            className="graph-node-source-chip-btn"
            aria-haspopup="dialog"
            dir="rtl"
            onClick={(e) => {
              openEntitySnippetPopup(
                {
                  id: `node-parent:${ps.nodeId}`,
                  labelHe: ps.labelHe,
                  edgeKind: "verified",
                  badgeLabel: dict.graphNodePrimarySourceHeading,
                  nodeKind: "CanonicalSource",
                  sefariaRef: ps.sefariaRef,
                  externalUrl: ext !== "" ? ext : undefined,
                  provider: ps.provider ?? parentSourceLocus?.source_provider,
                  fragmentHe: parentSnippetHe !== "" ? parentSnippetHe : undefined,
                },
                e.currentTarget,
              );
            }}
          >
            {ps.labelHe}
          </button>
          {ext !== "" && (
            <a
              className="ext-link"
              href={ext}
              target="_blank"
              rel="noopener noreferrer"
              dir={dir}
            >
              <span>{dict.compassPopupOpenInSefaria}</span>
              <ExternalLinkIcon size={12} />
            </a>
          )}
        </div>
        {hasParentSourceRef && sourcesLoading && parentSnippetHe === "" ? (
          <p className="graph-node-empty" dir={dir}>
            {dict.graphNodeLoadingSourceSnippet}
          </p>
        ) : parentSnippetHe !== "" ? (
          <blockquote className="graph-node-source-snippet" dir="rtl">
            {parentSnippetHe}
          </blockquote>
        ) : null}
      </section>
    );
  };

  return (
    <article className="graph-node-page" dir={dir} aria-labelledby="graph-node-page-title">
      <nav
        className="graph-node-breadcrumb no-print"
        dir={dir}
        aria-label={dict.graphNodeBreadcrumbAria}
      >
        {backToOriginHref !== null && originEntry !== undefined && (
          <a
            className="subtle-btn graph-node-back-btn"
            href={backToOriginHref}
            dir={dir}
          >
            <ChevronStartIcon size={14} className="icon-directional" />
            <span>{dict.graphNodeBackToMaamar}</span>
            <bdi dir="rtl" className="graph-node-back-title">
              {originEntry.header_he}
            </bdi>
          </a>
        )}
        <a className="subtle-btn" href={browseHref} dir={dir}>
          {dict.graphNodeBrowseIndex}
        </a>
        <a className="subtle-btn" href={allTopicsHref} dir={dir}>
          {dict.subtabConcepts}
        </a>
      </nav>

      <header className="graph-node-hero" dir={dir}>
        <div className="graph-node-meta-row" dir={dir}>
          <span className={`graph-node-kind-badge kind-${detail.kind.toLowerCase()}`} dir={dir}>
            {graphNodeKindLabel(dict, detail.kind)}
          </span>
          {detail.facetLabelHe !== undefined && (
            <span className="occ-chip" dir="rtl">
              {detail.facetLabelHe}
            </span>
          )}
          <span className="occ-chip" dir={dir}>
            {dict.graphNodeConnectionsCount(detail.discourses.length)}
          </span>
        </div>

        <h2 id="graph-node-page-title" className="graph-node-title" dir="rtl">
          {isNotFound ? dict.graphNodeNoDiscourses : detail.titleHe}
        </h2>

        {detail.subtitleHe !== undefined && (
          <p className="graph-node-subtitle" dir="rtl">
            {detail.subtitleHe}
          </p>
        )}

        {detail.aliasesHe.length > 0 && (
          <div className="graph-node-aliases" dir={dir}>
            <span className="graph-node-meta-label">{dict.graphNodeAliasesLabel}:</span>{" "}
            <span dir="rtl">{detail.aliasesHe.join(" · ")}</span>
          </div>
        )}

        {detail.keywordsHe.length > 0 && (
          <div className="graph-node-keywords" dir="rtl">
            {detail.keywordsHe.slice(0, 10).map((kw) => (
              <span key={kw} className="occ-chip">
                {kw}
              </span>
            ))}
          </div>
        )}
      </header>

      {isLoading ? (
        <div className="graph-node-empty" dir={dir}>
          {dict.graphNodeLoading}
        </div>
      ) : (
        <>
          {(hasSummary || hasPrimarySource) && (
            <div className={hasTopBento ? "graph-node-bento-row" : undefined}>
              {hasSummary && (
                <section className="graph-node-card graph-node-summary-card" dir={dir}>
                  <h3 className="graph-node-section-title" dir={dir}>
                    {detail.isHalachaSynthesis === true
                      ? dict.halachaBridgeLabel
                      : dict.graphNodeSummaryHeading}
                  </h3>
                  {detail.halachaWorkHe !== undefined && (
                    <div className="graph-node-meta-row" dir={dir}>
                      <span className="occ-chip" dir="rtl">
                        {detail.halachaWorkHe}
                      </span>
                    </div>
                  )}
                  <p className="graph-node-summary-text" dir="rtl">
                    {detail.summaryHe ?? detail.halachaBridgeTextHe}
                  </p>
                </section>
              )}
              {renderPrimarySourceCard()}
            </div>
          )}

          {/* Full-width non-hairball Radial Sector Constellation Graph */}
          <RelatedConceptsGraph
            centerTitleHe={detail.titleHe}
            centerKind={detail.kind}
            centerKindLabel={graphNodeKindLabel(dict, detail.kind)}
            relatedNodes={detail.relatedNodes}
            fromMaamarId={fromMaamarId}
            uiLang={uiLang}
            getKindLabel={(kind) => graphNodeKindLabel(dict, kind)}
          />

          {/* Full-width Classical Sources chip grid (clicking any chip opens EntitySnippetPopup) */}
          <section className="graph-node-card" dir={dir}>
            <h3 className="graph-node-section-title" dir={dir}>
              {dict.graphNodeSourcesHeading} ({detail.connectedSources.length})
            </h3>
            {detail.connectedSources.length === 0 ? (
              <p className="graph-node-empty" dir={dir}>
                {dict.graphNodeNoSources}
              </p>
            ) : (
              <ul className="graph-node-chip-grid is-sources" dir={dir}>
                {detail.connectedSources.map((src) => {
                  const ext = normalizeExternalUrl(src.externalUrl);
                  const isExternalGhost =
                    src.sefariaRef === undefined ||
                    src.sefariaRef === "" ||
                    src.sefariaRef.startsWith("External:");
                  const dynastyMasterId = isExternalGhost
                    ? resolveMasterIdForText(src.labelHe)
                    : null;
                  return (
                    <li key={src.nodeId} className="graph-node-source-item">
                      <button
                        type="button"
                        className={`graph-node-related-chip is-source${dynastyMasterId !== null ? " is-dynasty-master" : ""}`}
                        data-sefaria-ref={src.sefariaRef}
                        data-master-id={dynastyMasterId ?? undefined}
                        aria-haspopup="dialog"
                        dir="rtl"
                        onClick={(e) => {
                          if (dynastyMasterId !== null) {
                            openDynastyMasterPopup(dynastyMasterId, e.currentTarget);
                            return;
                          }
                          openEntitySnippetPopup(
                            {
                              id: `node-src:${src.nodeId}`,
                              labelHe: src.labelHe,
                              edgeKind: "verified",
                              badgeLabel: src.isDirect
                                ? dict.graphNodeDirectSource
                                : dict.graphNodeSharedSource,
                              nodeKind: "CanonicalSource",
                              sefariaRef: src.sefariaRef,
                              externalUrl: ext !== "" ? ext : undefined,
                              provider: src.provider,
                            },
                            e.currentTarget,
                          );
                        }}
                      >
                        <span className="graph-node-related-label">
                          {src.labelHe}
                          {ext !== "" ? <ExternalLinkIcon size={11} /> : null}
                        </span>
                        <span className="graph-node-related-meta" dir={dir}>
                          {src.isDirect ? dict.graphNodeDirectSource : dict.graphNodeSharedSource}
                          {src.sharedCount > 1 ? ` · ${String(src.sharedCount)}` : ""}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* Full-width balanced Connected Discourses grid (zero empty sidebar void) */}
          <section className="graph-node-card" dir={dir}>
            <h3 className="graph-node-section-title" dir={dir}>
              {dict.graphNodeDiscoursesHeading} ({detail.discourses.length})
            </h3>
            {detail.discourses.length === 0 ? (
              <p className="graph-node-empty" dir={dir}>
                {dict.graphNodeNoDiscourses}
              </p>
            ) : (
              <ul className="graph-node-discourses-grid">
                {detail.discourses.map((d) => {
                  const href =
                    actions.buildMaamarUrl?.(d.maamarId, {
                      seg: d.segIndex ?? null,
                    }) ??
                    `/maamar/${d.maamarId}${d.segIndex !== undefined && d.segIndex > 0 ? `/${String(d.segIndex)}` : ""}`;
                  const yearDisp =
                    d.yearHe !== undefined ? formatHebrewYearDisplay(d.yearHe) : "";
                  const secLabel =
                    d.sectionId !== undefined
                      ? sectionTitleUi(
                          uiLang,
                          d.sectionId,
                          tocById[d.maamarId]?.section_title_he ?? "",
                        )
                      : "";
                  const segLabel =
                    d.segIndex !== undefined
                      ? uiLang === "en"
                        ? `Seg. ${String(d.segIndex)}`
                        : `אות ${intToGematria(d.segIndex)}`
                      : "";
                  const metaLine = [secLabel, yearDisp, segLabel].filter(Boolean).join(" · ");
                  return (
                    <li key={d.maamarId} className="graph-node-discourse-item">
                      <a
                        className="graph-node-link-card"
                        href={href}
                        aria-haspopup="dialog"
                        dir="rtl"
                        onClick={(e) => {
                          handleMaamarChipClick(e, {
                            id: `node-maamar:${d.maamarId}:${String(d.segIndex ?? 0)}`,
                            maamarId: d.maamarId,
                            labelHe: d.headerHe,
                            subLabelHe: metaLine,
                            segIndex: d.segIndex ?? null,
                            href,
                            fragmentHe: d.excerptHe,
                            biurNoteHe: d.noteHe,
                          });
                        }}
                      >
                        <div className="graph-node-link-head">
                          <strong dir="rtl">{d.headerHe}</strong>
                          <span className="graph-node-link-meta" dir={dir}>
                            {metaLine}
                          </span>
                        </div>
                        {d.excerptHe !== undefined && d.excerptHe !== "" && (
                          <p className="graph-node-excerpt" dir="rtl">
                            {d.excerptHe}
                          </p>
                        )}
                        {d.noteHe !== undefined && d.noteHe !== "" && (
                          <p className="graph-node-note" dir="rtl">
                            {d.noteHe}
                          </p>
                        )}
                      </a>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </>
      )}
    </article>
  );
});
