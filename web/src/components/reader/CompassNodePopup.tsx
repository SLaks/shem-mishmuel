import { memo, type ReactNode } from "react";
import type { CompiledGraphIndex } from "../../lib/graphQuery.ts";
import type {
  CompassDirection,
  GraphDocument,
  Maamar,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import { EntitySnippetPopup } from "../common/EntitySnippetPopup.tsx";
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

/**
 * Thin wrapper delegating Compass node popups to the shared `EntitySnippetPopup`
 * component so Compass, `/topics/node`, `/topics/*`, `/sources`, and Reader chips
 * share one consistent popup implementation.
 */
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
  return (
    <EntitySnippetPopup
      item={item}
      anchorEl={anchorEl}
      containerEl={containerEl}
      currentMaamar={currentMaamar}
      tocById={tocById}
      compiledTopology={compiledTopology}
      graphDoc={graphDoc}
      uiLang={uiLang}
      popupId="compass-node-popup"
      onClose={onClose}
      onNavigateMaamarViaCompass={onNavigateMaamarViaCompass}
    />
  );
});
