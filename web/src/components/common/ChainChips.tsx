import { memo, type ReactNode } from "react";
import { formatRefUi, getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { Citation, CitationChainNode, UiLang } from "../../types/corpus.ts";

export interface ChainChipsProps {
  readonly citation: Citation;
  readonly uiLang: UiLang;
  readonly interactive?: boolean;
  readonly onNavigateNode?: (node: CitationChainNode, href: string) => void;
}

export const ChainChips = memo(function ChainChips({
  citation,
  uiLang,
  interactive = true,
  onNavigateNode,
}: ChainChipsProps): ReactNode {
  const via = citation.cited_via ?? [];
  const children = citation.chain_children ?? [];
  if (via.length === 0 && children.length === 0) return null;

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const renderNodeList = (label: string, nodes: readonly CitationChainNode[], prefix: string): ReactNode => {
    if (nodes.length === 0) return null;
    return (
      <div className="citation-chain-bar" dir={dir}>
        <span className="chain-role-lbl">{label}</span>
        {nodes.map((n, idx) => {
          const unavail = n.source_text_available === false || n.source_provider === "unavailable";
          const refTxt = formatRefUi(n.sefaria_ref, n.display_he);
          const chipLabel = `${unavail ? "○ " : ""}${refTxt}`;
          const cls = `chain-chip${unavail ? " unavailable" : ""}`;
          const title = unavail ? dict.unavailableIntermediaryHint : undefined;
          const key = `${prefix}-${n.citation_id ?? refTxt}-${String(idx)}`;

          if (interactive && actions.findChainTargetHref) {
            const href = actions.findChainTargetHref(n);
            if (href) {
              return (
                <a
                  key={key}
                  className={cls}
                  href={href}
                  dir="auto"
                  title={title}
                  onClick={
                    onNavigateNode !== undefined
                      ? (e) => {
                          if (
                            e.button === 0 &&
                            !e.ctrlKey &&
                            !e.metaKey &&
                            !e.shiftKey &&
                            !e.altKey
                          ) {
                            onNavigateNode(n, href);
                          }
                        }
                      : undefined
                  }
                >
                  {chipLabel}
                </a>
              );
            }
          }
          return (
            <span key={key} className={cls} dir="auto" title={title}>
              {chipLabel}
            </span>
          );
        })}
      </div>
    );
  };

  return (
    <>
      {renderNodeList(dict.citedViaLabel, via, "via")}
      {renderNodeList(dict.chainChildrenLabel, children, "child")}
    </>
  );
});
