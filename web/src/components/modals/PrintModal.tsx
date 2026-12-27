import { useState, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { PrintPreset } from "../../types/corpus.ts";
import { PrintIcon } from "../common/Icons.tsx";

export function PrintModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const [preset, setPreset] = useState<PrintPreset>("30m");
  const [includeMavo, setIncludeMavo] = useState(true);
  const [includeGlosses, setIncludeGlosses] = useState(true);
  const [includeHearot, setIncludeHearot] = useState(true);
  const [includeIyunim, setIncludeIyunim] = useState(true);
  const [includeNotes, setIncludeNotes] = useState(true);
  const [twoColumn, setTwoColumn] = useState(false);
  const [dualBand, setDualBand] = useState(true);
  const [includeQr, setIncludeQr] = useState(true);

  const selectPreset = (nextPreset: PrintPreset): void => {
    setPreset(nextPreset);
    if (nextPreset === "1m") {
      setIncludeMavo(true);
      setIncludeGlosses(false);
      setIncludeHearot(false);
      setIncludeIyunim(false);
      setIncludeNotes(false);
      setTwoColumn(false);
      setDualBand(false);
    } else if (nextPreset === "5m") {
      setIncludeMavo(true);
      setIncludeGlosses(true);
      setIncludeHearot(true);
      setIncludeIyunim(false);
      setIncludeNotes(false);
      setTwoColumn(false);
      setDualBand(true);
    } else if (nextPreset === "folio") {
      setIncludeMavo(false);
      setIncludeGlosses(true);
      setIncludeHearot(true);
      setIncludeIyunim(true);
      setIncludeNotes(false);
      setTwoColumn(true);
      setDualBand(true);
    } else {
      setIncludeMavo(true);
      setIncludeGlosses(true);
      setIncludeHearot(true);
      setIncludeIyunim(true);
      setIncludeNotes(true);
      setTwoColumn(false);
      setDualBand(true);
    }
  };

  const handlePrint = (): void => {
    const actions = getAppBridgeActions();
    actions.applyPrintOptions?.({
      includeMavo,
      includeGlosses,
      includeHearot,
      includeIyunim,
      includeNotes,
      twoColumn,
      dualBand,
      includeQr,
      preset,
    });
  };

  return (
    <>
      <div className="print-presets-group" dir={dir}>
        <div className="prefs-group-label" dir={dir}>
          {dict.printPresetHeading}
        </div>
        <div className="print-preset-btns">
          {(
            [
              ["1m", dict.printPreset1m],
              ["5m", dict.printPreset5m],
              ["30m", dict.printPreset30m],
              [
                "folio",
                uiLang === "en"
                  ? "Classic 3-Band Folio"
                  : "צורת הדף המבואר (ג׳ מדורים)",
              ],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={`prefs-opt-btn${preset === id ? " active" : ""}`}
              data-print-preset={id}
              aria-pressed={preset === id}
              dir={dir}
              onClick={() => {
                selectPreset(id);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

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
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-dualband"
            checked={dualBand}
            onChange={(e) => {
              setDualBand(e.target.checked);
            }}
          />{" "}
          {dict.printOptDualBand}
        </label>
        <label className="print-opt-item">
          <input
            type="checkbox"
            id="popt-qr"
            checked={includeQr}
            onChange={(e) => {
              setIncludeQr(e.target.checked);
            }}
          />{" "}
          {dict.printOptQrCode}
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
