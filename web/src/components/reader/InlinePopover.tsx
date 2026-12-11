import type { ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { usePopoverSelector } from "../../reader/popoverStore.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { HighlightedExcerpt } from "../common/HighlightedExcerpt.tsx";

export function InlinePopover(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const rt = usePopoverSelector((s) => s.rt);
  const preview = usePopoverSelector((s) => s.preview);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const meta = rt.meta;
  const hasTypo = meta !== null && meta.typoSugg !== "";
  const hasRt = meta !== null && meta.rtText !== "";
  const hasGloss = meta !== null && meta.glossText !== "";
  const rowCount = (hasTypo ? 1 : 0) + (hasRt ? 1 : 0) + (hasGloss ? 1 : 0);

  const rtCls = [
    "rt-popover",
    "no-print",
    rt.visible ? "" : "hidden",
    hasTypo ? "is-typo" : "",
    hasGloss ? "is-gloss" : "",
    rowCount > 1 ? "is-combined" : "",
    rt.pinned ? "is-pinned" : "",
  ]
    .filter((c) => c !== "")
    .join(" ");

  return (
    <>
      <div
        id="preview-popover"
        className={`preview-popover no-print${preview.visible ? "" : " hidden"}`}
        role="tooltip"
        style={
          preview.visible
            ? { left: `${String(preview.left)}px`, top: `${String(preview.top)}px` }
            : undefined
        }
      >
        {preview.visible && (
          <>
            <div className="preview-popover-title" dir={dir}>
              {preview.title}
            </div>
            <div className="preview-popover-body" dir="rtl">
              {preview.kind === "citation" ? (
                preview.unavailableText ?? (
                  <HighlightedExcerpt
                    text={preview.rawExcerpt}
                    quoteSpans={preview.quoteSpans}
                    diyukSpan={preview.diyukSpan}
                    maxLen={200}
                  />
                )
              ) : (
                preview.snippetText
              )}
            </div>
          </>
        )}
      </div>

      <div
        id="rt-popover"
        className={rtCls}
        role="tooltip"
        dir="rtl"
        style={
          rt.visible
            ? { left: `${String(rt.left)}px`, top: `${String(rt.top)}px` }
            : undefined
        }
      >
        {rt.visible && meta !== null && (
          rt.simpleRtOnly ? (
            meta.rtText
          ) : (
            <>
              {hasTypo && (
                <div className="rt-popover-row rt-popover-typo-row" dir="rtl">
                  <div className="rt-popover-typo-header">
                    <span className="rt-popover-typo-tag" dir={dir}>
                      {dict.popoverTypoTag}
                    </span>
                    <span className="rt-popover-typo-sugg">{meta.typoSugg}</span>
                  </div>
                  {meta.typoNote !== "" && (
                    <span className="rt-popover-typo-note">{meta.typoNote}</span>
                  )}
                </div>
              )}

              {hasRt && (
                <div className="rt-popover-row rt-popover-rt-row" dir="rtl">
                  <span className="rt-popover-tag" dir={dir}>
                    {dict.popoverAbbrTag}
                  </span>
                  <span className="rt-popover-rt-text">{meta.rtText}</span>
                </div>
              )}

              {hasGloss && (
                <div className="rt-popover-row rt-popover-gloss-row" dir="rtl">
                  {meta.glossPhrase !== "" && (
                    <span className="rt-popover-gloss-phrase">
                      {meta.glossPhrase}
                    </span>
                  )}
                  <span className="rt-popover-gloss-text">{meta.glossText}</span>
                </div>
              )}

              {rt.pinned && (
                <div className="rt-popover-actions" dir={dir}>
                  <button
                    type="button"
                    className="rt-popover-report-btn"
                    id="btn-popover-report"
                    onClick={(e) => {
                      e.stopPropagation();
                      actions.reportMistakeFromPopover?.();
                    }}
                  >
                    {dict.reportMistakeItemBtn}
                  </button>
                </div>
              )}
            </>
          )
        )}
      </div>
    </>
  );
}
