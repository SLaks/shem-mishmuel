import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { usePopoverSelector } from "../../reader/popoverStore.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { HighlightedExcerpt } from "../common/HighlightedExcerpt.tsx";
import { FlagIcon, VerificationSeal } from "../common/Icons.tsx";
import styles from "./InlinePopover.module.css";

export const InlinePopover = memo(function InlinePopover(): ReactNode {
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
    styles["rtPopover"] ?? "",
    "no-print",
    rt.visible ? "" : "hidden",
    hasTypo ? (styles["isTypo"] ?? "") : "",
    hasGloss ? (styles["isGloss"] ?? "") : "",
    rowCount > 1 ? (styles["isCombined"] ?? "") : "",
    rt.pinned ? (styles["isPinned"] ?? "") : "",
  ]
    .filter((c) => c !== "")
    .join(" ");

  const rowCls = styles["rtPopoverRow"] ?? "";

  return (
    <>
      <div
        id="preview-popover"
        className={`${styles["previewPopover"] ?? ""} no-print${preview.visible ? "" : " hidden"}`}
        role="tooltip"
        style={
          preview.visible
            ? { left: `${String(preview.left)}px`, top: `${String(preview.top)}px` }
            : undefined
        }
      >
        {preview.visible && (
          <>
            <div className={styles["previewPopoverTitle"] ?? ""} dir={dir}>
              {preview.kind === "citation" && (
                <VerificationSeal status={preview.sealStatus} size={13} />
              )}
              <span>{preview.title}</span>
            </div>
            <div className={styles["previewPopoverBody"] ?? ""} dir="rtl">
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
                <div className={`${rowCls} ${styles["rtPopoverTypoRow"] ?? ""}`} dir="rtl">
                  <div className={styles["rtPopoverTypoHeader"] ?? ""}>
                    <span className={styles["rtPopoverTypoTag"] ?? ""} dir={dir}>
                      {dict.popoverTypoTag}
                    </span>
                    <span className={styles["rtPopoverTypoSugg"] ?? ""}>{meta.typoSugg}</span>
                  </div>
                  {meta.typoNote !== "" && (
                    <span className={styles["rtPopoverTypoNote"] ?? ""}>{meta.typoNote}</span>
                  )}
                </div>
              )}

              {hasRt && (
                <div className={`${rowCls} ${styles["rtPopoverRtRow"] ?? ""}`} dir="rtl">
                  <span className={styles["rtPopoverTag"] ?? ""} dir={dir}>
                    {dict.popoverAbbrTag}
                  </span>
                  <span className={styles["rtPopoverRtText"] ?? ""}>{meta.rtText}</span>
                </div>
              )}

              {hasGloss && (
                <div className={`${rowCls} ${styles["rtPopoverGlossRow"] ?? ""}`} dir="rtl">
                  {meta.glossPhrase !== "" && (
                    <span className={styles["rtPopoverGlossPhrase"] ?? ""}>
                      {meta.glossPhrase}
                    </span>
                  )}
                  <span className={styles["rtPopoverGlossText"] ?? ""}>{meta.glossText}</span>
                </div>
              )}

              {rt.pinned && (
                <div className={styles["rtPopoverActions"] ?? ""} dir={dir}>
                  <button
                    type="button"
                    className={styles["rtPopoverReportBtn"] ?? ""}
                    id="btn-popover-report"
                    onClick={(e) => {
                      e.stopPropagation();
                      actions.reportMistakeFromPopover?.();
                    }}
                  >
                    <FlagIcon size={12} />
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
});
