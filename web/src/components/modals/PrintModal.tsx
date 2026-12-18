import { useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { PrintIcon } from "../common/Icons.tsx";

export function PrintModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const [includeMavo, setIncludeMavo] = useState(true);
  const [includeGlosses, setIncludeGlosses] = useState(true);
  const [includeHearot, setIncludeHearot] = useState(true);
  const [includeIyunim, setIncludeIyunim] = useState(true);
  const [includeNotes, setIncludeNotes] = useState(true);
  const [twoColumn, setTwoColumn] = useState(false);

  const handlePrint = (): void => {
    const actions = getAppBridgeActions();
    actions.applyPrintOptions?.({
      includeMavo,
      includeGlosses,
      includeHearot,
      includeIyunim,
      includeNotes,
      twoColumn,
    });
  };

  return (
    <>
      <div className="print-options-list" dir={dir}>
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-mavo"
            checked={includeMavo}
            onChange={(e) => {
              setIncludeMavo(e.target.checked);
            }}
          />{" "}
          {dict.printOptMavo}
        </label>
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-glosses"
            checked={includeGlosses}
            onChange={(e) => {
              setIncludeGlosses(e.target.checked);
            }}
          />{" "}
          {dict.printOptGlosses}
        </label>
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-hearot"
            checked={includeHearot}
            onChange={(e) => {
              setIncludeHearot(e.target.checked);
            }}
          />{" "}
          {dict.printOptHearot}
        </label>
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-iyunim"
            checked={includeIyunim}
            onChange={(e) => {
              setIncludeIyunim(e.target.checked);
            }}
          />{" "}
          {dict.printOptIyunim}
        </label>
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-notes"
            checked={includeNotes}
            onChange={(e) => {
              setIncludeNotes(e.target.checked);
            }}
          />{" "}
          {dict.printOptNotes}
        </label>
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-twocol"
            checked={twoColumn}
            onChange={(e) => {
              setTwoColumn(e.target.checked);
            }}
          />{" "}
          {dict.printOptTwoCol}
        </label>
      </div>
      <button type="button" id="btn-confirm-print" className="kinyan-reveal-btn" onClick={handlePrint}>
        <PrintIcon size={14} />
        {" "}
        {dict.printDoBtn}
      </button>
    </>
  );
}
