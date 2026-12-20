import { useQuery } from "@tanstack/react-query";
import { memo, useEffect, useMemo, useState, type ReactNode } from "react";
import { loadData, queryKeys } from "../../data/queries.ts";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { extractRelevantSnippet } from "../../reader/slipHelpers.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Maamar } from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";
import styles from "./CitationSlip.module.css";

export interface InSeferSnippetRowProps {
  readonly maamarId: string;
  readonly segIndex: number;
  readonly headerHe: string;
  readonly metaText: string;
  readonly href: string;
  readonly refId?: string;
  readonly sefariaRef?: string;
  readonly cueHe?: string;
  readonly fallbackAnchorText?: string;
  readonly onToggle?: () => void;
}

export const InSeferSnippetRow = memo(function InSeferSnippetRow({
  maamarId,
  segIndex,
  headerHe,
  metaText,
  href,
  refId,
  sefariaRef,
  cueHe,
  fallbackAnchorText,
  onToggle,
}: InSeferSnippetRowProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const showNikud = useAppSelector((s) => s.showNikud);
  const tocEntry = useAppSelector((s) => s.tocById[maamarId]);
  const cachedMaamar = useAppSelector((s) => s.maamarCache[maamarId]);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const [isOpen, setIsOpen] = useState(false);

  const shardPath = tocEntry?.shard_path ?? "";
  const { data: fetchedMaamar, isLoading } = useQuery({
    queryKey:
      shardPath !== ""
        ? queryKeys.maamar(maamarId, shardPath)
        : (["corpus", "maamar", "insefer-none", maamarId] as const),
    queryFn: () => loadData<Maamar>(shardPath),
    enabled: isOpen && shardPath !== "" && cachedMaamar === undefined,
    ...(cachedMaamar !== undefined ? { initialData: cachedMaamar } : {}),
  });

  useEffect(() => {
    if (fetchedMaamar !== undefined && cachedMaamar === undefined) {
      actions.cacheMaamar?.(maamarId, fetchedMaamar);
    }
  }, [actions, cachedMaamar, fetchedMaamar, maamarId]);

  const targetMaamar = cachedMaamar ?? fetchedMaamar;

  const snippet = useMemo(() => {
    if (targetMaamar === undefined) return null;
    return extractRelevantSnippet(targetMaamar, {
      segIndex,
      ...(refId !== undefined ? { refId } : {}),
      ...(sefariaRef !== undefined ? { sefariaRef } : {}),
      ...(fallbackAnchorText !== undefined ? { fallbackAnchorText } : {}),
      showNikud,
    });
  }, [fallbackAnchorText, refId, segIndex, sefariaRef, showNikud, targetMaamar]);

  const segLabel =
    uiLang === "en" ? `Seg. ${String(segIndex)}` : `אות ${intToGematria(segIndex)}`;

  return (
    <div className={styles["row"] ?? ""}>
      <div className={styles["rowHead"] ?? ""}>
        <a className={styles["rowLink"] ?? ""} href={href} dir="rtl">
          {headerHe}
        </a>
        <span className={styles["rowMeta"] ?? ""}>
          {[metaText, segLabel].filter(Boolean).join(" · ")}
        </span>
      </div>
      {cueHe !== undefined && cueHe !== "" && (
        <div className={styles["rowNote"] ?? ""} dir="rtl">
          {cueHe}
        </div>
      )}
      <details
        className={styles["detailsBlock"] ?? ""}
        open={isOpen}
        onToggle={(e) => {
          const next = e.currentTarget.open;
          setIsOpen(next);
          onToggle?.();
        }}
      >
        <summary>{dict.slipShowSnippet}</summary>
        <div className={styles["detailsExcerpt"] ?? ""} dir="rtl">
          {snippet !== null ? (
            <>
              {snippet.stepHe !== "" && (
                <div className={styles["snippetStep"] ?? ""} dir="rtl">
                  {snippet.stepHe}
                </div>
              )}
              <div>
                {snippet.hasEllipsisStart ? "…" : ""}
                {snippet.before}
                {snippet.match !== "" && (
                  <mark className="cit-quote-mark">{snippet.match}</mark>
                )}
                {snippet.after}
                {snippet.hasEllipsisEnd ? "…" : ""}
              </div>
            </>
          ) : isLoading ? (
            <div className={styles["rowMeta"] ?? ""} dir={dir}>
              {dict.slipLoadingSnippet}
            </div>
          ) : fallbackAnchorText !== undefined && fallbackAnchorText !== "" ? (
            <div>
              <mark className="cit-quote-mark">{fallbackAnchorText}</mark>
            </div>
          ) : (
            <div className={styles["rowMeta"] ?? ""} dir={dir}>
              {dict.slipNoSnippet}
            </div>
          )}
        </div>
      </details>
    </div>
  );
});
