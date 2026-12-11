import { useQuery } from "@tanstack/react-query";
import { memo, useEffect, type ReactNode } from "react";
import { fetchMaamar, queryKeys } from "../../data/queries.ts";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { SelfRef } from "../../types/corpus.ts";
import { intToGematria, safeHttpUrl } from "../../utils/format.ts";

export const SelfRefDrawerContent = memo(function SelfRefDrawerContent({ sr }: { readonly sr: SelfRef }): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const tocById = useAppSelector((s) => s.tocById);
  const maamarCache = useAppSelector((s) => s.maamarCache);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const targetMid = sr.target_maamar_id && tocById[sr.target_maamar_id] ? sr.target_maamar_id : null;
  const targetToc = targetMid ? tocById[targetMid] : undefined;
  const cachedTarget = targetMid ? maamarCache[targetMid] : undefined;

  const { data: queriedTarget } = useQuery({
    queryKey:
      targetMid !== null && targetToc?.shard_path
        ? queryKeys.maamar(targetMid, targetToc.shard_path)
        : (["corpus", "maamar", "none"] as const),
    queryFn: () => fetchMaamar(targetMid ?? "", targetToc?.shard_path ?? ""),
    enabled: targetMid !== null && Boolean(targetToc?.shard_path),
    ...(cachedTarget !== undefined ? { initialData: cachedTarget } : {}),
  });

  useEffect(() => {
    if (targetMid !== null && queriedTarget !== undefined && cachedTarget === undefined) {
      actions.cacheMaamar?.(targetMid, queriedTarget);
    }
  }, [actions, cachedTarget, queriedTarget, targetMid]);

  const resolvedTarget = cachedTarget ?? queriedTarget;
  const targetSegIdx =
    sr.target_seg_index !== undefined && sr.target_seg_index > 0 ? sr.target_seg_index : 1;
  const targetSegG = intToGematria(targetSegIdx);
  const internalHref = targetMid
    ? actions.buildMaamarUrl
      ? actions.buildMaamarUrl(targetMid, { seg: targetSegIdx })
      : `/maamar/${encodeURIComponent(targetMid)}/${String(targetSegIdx)}`
    : "";
  const assembledSummary = resolvedTarget?.mavo?.summary_he || targetToc?.one_line_summary_he || "";
  const targetSegStep =
    resolvedTarget?.segments.find((s) => s.seg_index === targetSegIdx)?.step_he || "";
  const extUrl = safeHttpUrl(sr.sefaria_url);
  const segG = intToGematria(sr.seg_index);
  const shared = sr.shared_source_refs ?? [];

  return (
    <>
      <div
        dir={dir}
        style={{
          marginBottom: "0.9rem",
          display: "flex",
          gap: "0.4rem",
          alignItems: "center",
          flexWrap: "wrap",
        }}
      >
        <span className="occ-chip" dir="rtl">
          {sr.display_ref_he ?? ""}
        </span>
        <span className="seg-role-tag" dir={dir}>
          {dict.methodBlindAgent}
        </span>
      </div>

      {targetToc && (
        <div className="drawer-box yesod-card" data-selfref-assembled-box="1" style={{ marginBottom: "0.9rem" }}>
          <div
            dir="rtl"
            style={{
              fontFamily: "var(--font-makor)",
              fontWeight: 700,
              fontSize: "1.08rem",
              color: "var(--ink-primary)",
              marginBottom: "0.2rem",
            }}
          >
            {targetToc.header_he}
          </div>
          <div dir="rtl" style={{ fontSize: "0.84rem", color: "var(--ink-muted)", marginBottom: "0.45rem" }}>
            {[targetToc.section_title_he, targetToc.year_he, targetToc.occasion_label_he]
              .filter(Boolean)
              .join(" · ")}
          </div>
          {assembledSummary ? (
            <>
              <div dir={dir} style={{ fontWeight: 700, fontSize: "0.86rem", marginBottom: "0.2rem" }}>
                {dict.selfRefSummaryLabel}
              </div>
              <div data-selfref-summary-body="" dir="rtl" style={{ fontSize: "0.94rem", lineHeight: 1.68 }}>
                {assembledSummary}
              </div>
            </>
          ) : (
            <div data-selfref-summary-body="" dir="rtl" style={{ fontSize: "0.94rem", lineHeight: 1.68 }} />
          )}
          <div
            data-selfref-seg-step=""
            style={{
              marginTop: "0.55rem",
              paddingTop: "0.45rem",
              borderTop: "1px solid var(--border-subtle, rgba(0,0,0,0.08))",
              display: targetSegStep ? undefined : "none",
            }}
          >
            <div dir={dir} style={{ fontWeight: 700, fontSize: "0.84rem", marginBottom: "0.15rem" }}>
              {dict.selfRefTargetParagraphStepLabel(targetSegG, targetSegIdx)}
            </div>
            <div data-selfref-seg-step-body="" dir="rtl" style={{ fontSize: "0.91rem", color: "var(--ink-secondary)" }}>
              {targetSegStep}
            </div>
          </div>
        </div>
      )}

      <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.35rem", fontSize: "0.92rem" }}>
        {sr.cue_kind === "same_maamar" ? dict.selfRefSameMaamarLabel : dict.selfRefTargetLabel}
      </div>
      <div className="iyun-quote" dir="rtl" style={{ fontSize: "1.08rem", lineHeight: 1.85 }}>
        {sr.target_excerpt_he ?? ""}
      </div>

      <div style={{ margin: "0.85rem 0", fontSize: "0.92rem", color: "var(--ink-secondary)" }}>
        <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.2rem" }}>
          {dict.selfRefAnchorExcerptLabel(segG, sr.seg_index)}
        </div>
        <div dir="rtl">”{sr.source_anchor?.exact_text || ""}“</div>
      </div>

      {shared.length > 0 && (
        <div className="citation-chain-bar" dir={dir} style={{ marginBottom: "0.9rem" }}>
          <span className="chain-role-lbl">{dict.selfRefSharedSourcesLabel}</span>
          {shared.map((s, idx) => (
            <span key={`${s}-${String(idx)}`} className="chain-chip" dir="ltr">
              {s}
            </span>
          ))}
        </div>
      )}

      <div dir={dir} style={{ margin: "1.1rem 0", display: "flex", gap: "0.55rem", flexWrap: "wrap" }}>
        {internalHref && (
          <a className="kinyan-reveal-btn" dir={dir} href={internalHref}>
            {dict.selfRefOpenParagraph(targetSegG, targetSegIdx)}
          </a>
        )}
        {extUrl && (
          <a className="subtle-btn ext-link" dir={dir} href={extUrl} target="_blank" rel="noopener noreferrer">
            {dict.selfRefOpenSefaria}
          </a>
        )}
        <button type="button" className="subtle-btn" dir={dir} data-report-drawer="selfref">
          {dict.reportMistakeItemBtn}
        </button>
      </div>
    </>
  );
});
