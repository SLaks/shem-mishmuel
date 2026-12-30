import { Fragment, memo, useMemo, type ReactNode } from "react";
import {
  buildAnnotatedMakorNodes,
  type MakorNode,
  type NumberedCitation,
  type PivotCharRange,
} from "../../reader/makorSegments.ts";
import type { Segment, SelfRef, TocEntry } from "../../types/corpus.ts";
import { ReturnTrailIcon } from "../common/Icons.tsx";

export interface SegmentMakorProps {
  readonly segment: Segment;
  readonly citations: readonly NumberedCitation[];
  readonly selfRefs: readonly SelfRef[];
  readonly showNikud: boolean;
  readonly showPunct: boolean;
  readonly pivotRanges?: readonly PivotCharRange[];
  readonly rangeStart?: number;
  readonly rangeEnd?: number;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly buildCitHref: (cit: NumberedCitation, anchorIdx: number) => string;
  readonly buildSelfRefHref: (sr: SelfRef, segIndex: number) => string;
}

function renderMakorNode(node: MakorNode): ReactNode {
  switch (node.kind) {
    case "text":
      return node.text;

    case "cit-sup":
      return (
        <a
          key={node.key}
          className={`cit-sup${node.isImplicitAllusion === true ? " cit-sup-implicit" : ""}`}
          dir="ltr"
          href={node.href}
          data-cit-id={node.citationId}
          data-anchor-idx={node.anchorIdx}
          data-cit-mode={node.isImplicitAllusion === true ? "implicit_allusion" : undefined}
          title={node.title}
        >
          {node.num}
        </a>
      );

    case "cit-sup-group":
      return (
        <span key={node.key} className="cit-sup-group" dir="ltr">
          {node.items.map((item, idx) => (
            <Fragment key={item.key}>
              {idx > 0 && (
                <span className="cit-sup-sep" aria-hidden="true">
                  {", "}
                </span>
              )}
              <a
                className={`cit-sup${item.isImplicitAllusion === true ? " cit-sup-implicit" : ""}`}
                dir="ltr"
                href={item.href}
                data-cit-id={item.citationId}
                data-anchor-idx={item.anchorIdx}
                data-cit-mode={item.isImplicitAllusion === true ? "implicit_allusion" : undefined}
                title={item.title}
              >
                {item.num}
              </a>
            </Fragment>
          ))}
        </span>
      );

    case "typo":
      return (
        <span
          key={node.key}
          className="text-typo"
          tabIndex={node.tabIndex}
          role={node.tabIndex !== undefined ? "note" : undefined}
          aria-label={
            node.tabIndex !== undefined && node.sugg !== ""
              ? `צ״ל: ${node.sugg}`
              : undefined
          }
          title=""
          data-typo-id={node.typoId}
          data-typo-orig={node.orig}
          data-typo-sugg={node.sugg}
          data-typo-note={node.note}
        >
          {node.children.map(renderMakorNode)}
          {node.inlineCorr !== null && (
            <span className="typo-inline-corr" aria-hidden="true">
              {node.inlineCorr}
            </span>
          )}
        </span>
      );

    case "rt":
      return (
        <span
          key={node.key}
          className={`rt-abbr${node.hasTypo ? " rt-has-typo" : ""}`}
          tabIndex={node.tabIndex}
          role={node.tabIndex !== undefined ? "note" : undefined}
          aria-label={
            node.tabIndex !== undefined && node.expanded !== ""
              ? `ר״ת: ${node.expanded}`
              : undefined
          }
          title=""
          data-rt-id={node.rtId}
          data-expanded={node.expanded}
        >
          {node.children.map(renderMakorNode)}
          {node.inlineExp !== null && (
            <span className="rt-inline-exp" aria-hidden="true">
              {node.inlineExp}
            </span>
          )}
        </span>
      );

    case "gloss": {
      const cls = `term-gloss${node.hasRt ? " term-gloss-has-rt" : ""}${node.hasTypo ? " term-gloss-has-typo" : ""}`;
      return (
        <span
          key={node.key}
          className={cls}
          tabIndex={node.tabIndex}
          role={node.tabIndex !== undefined ? "note" : undefined}
          aria-label={
            node.tabIndex !== undefined && node.gloss !== ""
              ? `${node.phrase}: ${node.gloss}`
              : undefined
          }
          title=""
          data-gloss-id={node.glossId}
          data-gloss-phrase={node.phrase}
          data-gloss={node.gloss}
        >
          {node.children.map(renderMakorNode)}
        </span>
      );
    }

    case "cit-phrase":
      return (
        <a
          key={node.key}
          className={`cit-phrase${node.isUnconfirmed ? " cit-phrase-unconfirmed" : ""}${node.isImplicitAllusion === true ? " cit-phrase-implicit" : ""}`}
          href={node.href}
          data-cit-id={node.citationId}
          data-cit-ids={node.citationIds}
          data-anchor-idx={node.anchorIdx}
          data-cit-mode={node.isImplicitAllusion === true ? "implicit_allusion" : undefined}
          title={node.title}
        >
          {node.children.map(renderMakorNode)}
        </a>
      );

    case "self-ref":
      return (
        <a
          key={node.key}
          className="self-ref-link"
          href={node.href}
          data-selfref-id={node.selfRefId}
          title={node.title}
        >
          {node.children.map(renderMakorNode)}
          {node.showBadge && (
            <span className="self-ref-inline-badge" aria-hidden="true">
              <ReturnTrailIcon size={12} />
            </span>
          )}
        </a>
      );

    case "pivot":
      return (
        <strong key={node.key} className="discourse-pivot">
          {node.children.map(renderMakorNode)}
        </strong>
      );
  }
}

export const SegmentMakor = memo(function SegmentMakor({
  segment,
  citations,
  selfRefs,
  showNikud,
  showPunct,
  pivotRanges,
  rangeStart,
  rangeEnd,
  tocById,
  buildCitHref,
  buildSelfRefHref,
}: SegmentMakorProps): ReactNode {
  const nodes = useMemo(
    () =>
      buildAnnotatedMakorNodes({
        segment,
        citations,
        selfRefs,
        showNikud,
        showPunct,
        ...(pivotRanges !== undefined ? { pivotRanges } : {}),
        ...(rangeStart !== undefined ? { rangeStart } : {}),
        ...(rangeEnd !== undefined ? { rangeEnd } : {}),
        tocById,
        buildCitHref,
        buildSelfRefHref,
      }),
    [
      segment,
      citations,
      selfRefs,
      showNikud,
      showPunct,
      pivotRanges,
      rangeStart,
      rangeEnd,
      tocById,
      buildCitHref,
      buildSelfRefHref,
    ],
  );

  return (
    <p className="makor-passage" dir="rtl">
      {nodes.map((node, idx) =>
        node.kind === "text" ? (
          <Fragment key={`${node.key}:${String(idx)}`}>{node.text}</Fragment>
        ) : (
          renderMakorNode(node)
        ),
      )}
    </p>
  );
});
