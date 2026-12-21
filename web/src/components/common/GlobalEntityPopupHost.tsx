import { useQuery } from "@tanstack/react-query";
import { memo, useMemo, type ReactNode } from "react";
import { graphTopologyQueryOptions, hasDataModule } from "../../data/queries.ts";
import { getCompiledTopology } from "../../reader/engineAdapters.ts";
import { useAppSelector } from "../../state/appBridge.ts";
import {
  closeAuthorWorkPopup,
  closeDynastyMasterPopup,
  closeEntitySnippetPopup,
  useEntityPopupSelector,
} from "../../state/entityPopupStore.ts";
import { AuthorWorkPopup } from "./AuthorWorkPopup.tsx";
import { DynastyMasterPopup } from "./DynastyMasterPopup.tsx";
import { EntitySnippetPopup } from "./EntitySnippetPopup.tsx";

/**
 * Root-level host rendering global `EntitySnippetPopup`, `DynastyMasterPopup`,
 * and `AuthorWorkPopup` triggered across Reader, Topics, Sources, and Themes.
 */
export const GlobalEntityPopupHost = memo(function GlobalEntityPopupHost(): ReactNode {
  const entitySnippet = useEntityPopupSelector((s) => s.entitySnippet);
  const dynastyMaster = useEntityPopupSelector((s) => s.dynastyMaster);
  const authorWork = useEntityPopupSelector((s) => s.authorWork);
  const order = useEntityPopupSelector((s) => s.order);

  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const tocById = useAppSelector((s) => s.tocById);
  const graph = useAppSelector((s) => s.graph);

  const needsTopology = entitySnippet !== null || authorWork !== null;
  const topologyPath =
    manifest?.entrypoints.graph_topology ?? "data/indexes/graph_topology.json";
  const hasTopology = hasDataModule(topologyPath);
  const { data: topologyDoc } = useQuery({
    ...graphTopologyQueryOptions(topologyPath),
    enabled: needsTopology && hasTopology,
  });

  const compiledTopology = useMemo(
    () => (needsTopology ? getCompiledTopology(topologyDoc) : null),
    [needsTopology, topologyDoc],
  );

  if (entitySnippet === null && dynastyMaster === null && authorWork === null) return null;

  const entityIdx = order.indexOf("entity");
  const dynastyIdx = order.indexOf("dynasty");
  const authorWorkIdx = order.indexOf("authorWork");
  const entityZ = entityIdx >= 0 ? 1120 + entityIdx * 10 : 1120;
  const dynastyZ = dynastyIdx >= 0 ? 1120 + dynastyIdx * 10 : 1120;
  const authorWorkZ = authorWorkIdx >= 0 ? 1120 + authorWorkIdx * 10 : 1120;
  const topKind = order[order.length - 1];

  return (
    <>
      {entitySnippet !== null && (
        <EntitySnippetPopup
          item={entitySnippet.item}
          anchorEl={entitySnippet.anchorEl}
          containerEl={null}
          currentMaamar={currentMaamar}
          tocById={tocById}
          compiledTopology={compiledTopology}
          graphDoc={graph}
          uiLang={uiLang}
          popupId="entity-snippet-popup"
          zIndex={entityZ}
          isTopmost={topKind === "entity"}
          onClose={closeEntitySnippetPopup}
        />
      )}
      {dynastyMaster !== null && (
        <DynastyMasterPopup
          masterId={dynastyMaster.masterId}
          anchorEl={dynastyMaster.anchorEl}
          zIndex={dynastyZ}
          isTopmost={topKind === "dynasty"}
          onClose={closeDynastyMasterPopup}
        />
      )}
      {authorWork !== null && (
        <AuthorWorkPopup
          target={authorWork.target}
          anchorEl={authorWork.anchorEl}
          compiledTopology={compiledTopology}
          graphDoc={graph}
          tocById={tocById}
          zIndex={authorWorkZ}
          isTopmost={topKind === "authorWork"}
          onClose={closeAuthorWorkPopup}
        />
      )}
    </>
  );
});
