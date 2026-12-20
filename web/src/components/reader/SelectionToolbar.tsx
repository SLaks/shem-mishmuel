import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import {
  hideSelectionToolbar,
  usePopoverSelector,
} from "../../reader/popoverStore.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import {
  CopyIcon,
  FlagIcon,
  HighlightIcon,
  WordLookupIcon,
} from "../common/Icons.tsx";
import styles from "./SelectionToolbar.module.css";

export const SelectionToolbar = memo(function SelectionToolbar(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const tb = usePopoverSelector((s) => s.selectionToolbar);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const btnCls = styles["btn"] ?? "";

  return (
    <div
      id="selection-toolbar"
      className={`${styles["toolbar"] ?? ""} no-print${tb.visible ? "" : " hidden"}`}
      role="toolbar"
      aria-label={dict.selectionToolbarAria}
      dir={dir}
      style={
        tb.visible
          ? { left: `${String(tb.left)}px`, top: `${String(tb.top)}px` }
          : undefined
      }
    >
      {tb.visible && tb.segIndex !== null && (
        <>
          <button
            type="button"
            className={btnCls}
            id="sel-copy-cit"
            onClick={() => {
              if (tb.segIndex !== null) {
                actions.copySegmentWithAttribution?.(
                  tb.selectedText,
                  tb.segIndex,
                );
              }
              hideSelectionToolbar();
            }}
          >
            <CopyIcon size={14} />
            {dict.copyWithCitBtn}
          </button>
          <button
            type="button"
            className={btnCls}
            id="sel-add-hl"
            onClick={() => {
              if (tb.segIndex !== null) {
                actions.addHighlightSeg?.(tb.segIndex, tb.selectedText);
              }
              hideSelectionToolbar();
            }}
          >
            <HighlightIcon size={14} />
            {dict.highlightBtn}
          </button>
          <button
            type="button"
            className={btnCls}
            id="sel-word-lookup"
            onClick={() => {
              const firstToken = tb.selectedText.trim().split(/\s+/)[0] ?? "";
              if (firstToken !== "" && tb.segIndex !== null) {
                actions.openWordLookup?.({
                  rawWord: firstToken,
                  pointedWord: firstToken,
                  segIndex: tb.segIndex,
                  left: tb.left + 80,
                  top: tb.top + 36,
                });
              }
              hideSelectionToolbar();
            }}
          >
            <WordLookupIcon size={14} />
            {dict.wordLookupBtn}
          </button>
          <button
            type="button"
            className={btnCls}
            id="sel-report-mistake"
            onClick={() => {
              if (tb.segIndex !== null) {
                actions.reportMistakeFromSelection?.(
                  tb.segIndex,
                  tb.selectedText,
                );
              }
              hideSelectionToolbar();
            }}
          >
            <FlagIcon size={14} />
            {dict.reportMistakeSelBtn}
          </button>
        </>
      )}
    </div>
  );
});
