import { memo, type ReactNode } from "react";
import {
  REL_LABELS,
  authorNameUi,
  courtLabelUi,
  formatRefUi,
  getUiDir,
  getUiStrings,
  seferTitleUi,
  streamLabelUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Parallel } from "../../types/corpus.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { LabeledHebrewCard } from "../common/LabeledHebrewCard.tsx";
import { MasterNameButton } from "../common/MasterNameButton.tsx";
import { SourceLicenseBar } from "../common/SourceLicenseBar.tsx";

export const ParallelDrawerContent = memo(function ParallelDrawerContent({ par }: { readonly par: Parallel }): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const tocById = useAppSelector((s) => s.tocById);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();
  const relMap = REL_LABELS[uiLang];

  const seferUi = seferTitleUi(par.target_work.sefer_he);
  const authorUi = authorNameUi(uiLang, par.target_work.author_he ?? "");
  const streamKey = par.target_work.intellectual_stream || "kabbalah_rishonim";
  const streamLbl = streamLabelUi(uiLang, par.target_work);
  const pRefUi = formatRefUi(par.sefaria_ref, par.display_ref_he);
  const relKey = par.relationship_type ?? "";
  const relLabel = relMap[relKey] ?? relKey;

  const extHref = safeHttpUrl(par.sefaria_url) || safeHttpUrl(par.source_url);
  const openLbl =
    par.source_provider && par.source_provider !== "sefaria"
      ? dict.openExternalSource
      : dict.openSeferInSefaria(seferUi);
  const targetMid = par.target_maamar_id && tocById[par.target_maamar_id] ? par.target_maamar_id : null;
  const internalHref =
    targetMid && actions.buildMaamarUrl ? actions.buildMaamarUrl(targetMid) : targetMid ? `/maamar/${encodeURIComponent(targetMid)}` : "";
  const auditId = par.verification?.audit_id || "";
  const auditHref = auditId && actions.buildAuditUrl ? actions.buildAuditUrl(auditId) : "";

  const leadPrompt = par.guiding_question_he || par.one_line_note_he || "";
  const leadLbl = par.guiding_question_he ? dict.guidingQuestionPrefix : dict.oneLineNotePrefix;

  return (
    <>
      <div
        style={{
          display: "flex",
          gap: "0.45rem",
          flexWrap: "wrap",
          alignItems: "center",
          marginBottom: "0.85rem",
        }}
        dir={dir}
      >
        <span className={`stream-pill stream-${streamKey}`} dir={dir}>
          {streamLbl}
        </span>
        {par.target_work.court_id && (
          <span className="court-pill" dir={dir}>
            {courtLabelUi(uiLang, par.target_work.court_id)}
          </span>
        )}
        {par.target_work.reliability === "oral_tradition" && (
          <span className="oral-tradition-badge" dir={dir}>
            {dict.oralTraditionBadge}
          </span>
        )}
        <span className="seg-role-tag" dir={dir}>
          {relLabel}
        </span>
        {par.explicit_author_self_ref === true && (
          <span className="self-ref-badge" dir={dir}>
            {dict.explicitSelfRefBadge}
            {par.self_ref_cue_he ? ` · “${par.self_ref_cue_he}”` : ""}
          </span>
        )}
      </div>

      {par.shared_anchors && par.shared_anchors.length > 0 && (
        <div className="citation-chain-bar" dir={dir} style={{ marginBottom: "0.75rem" }}>
          <span className="chain-role-lbl">{dict.sharedAnchorsPrefix}</span>
          {par.shared_anchors.map((sa, idx) => (
            <span key={`${sa}-${String(idx)}`} className="chain-chip" dir="ltr">
              {sa}
            </span>
          ))}
        </div>
      )}

      <div className="drawer-box">
        <div
          dir="rtl"
          style={{
            fontFamily: "var(--font-makor)",
            fontSize: "1.15rem",
            fontWeight: 700,
            color: "var(--ink-primary)",
          }}
        >
          {pRefUi}
        </div>
        {authorUi && (
          <div dir={dir} style={{ color: "var(--ink-muted)", fontSize: "0.85rem", marginTop: "0.2rem" }}>
            <MasterNameButton
              text={authorUi}
              matchText={par.target_work.author_he ?? ""}
              uiLang={uiLang}
              dir={dir}
            />
          </div>
        )}
      </div>

      {leadPrompt && (
        <LabeledHebrewCard cardClass="yesod-card" labelText={leadLbl} uiLang={uiLang}>
          {leadPrompt}
        </LabeledHebrewCard>
      )}

      <blockquote className="iyun-quote" dir="rtl" style={{ margin: "0.9rem 0" }}>
        ”{par.target_excerpt_he ?? ""}“
      </blockquote>

      <SourceLicenseBar item={par} uiLang={uiLang} compact={false} />

      <div className="drawer-box" style={{ marginTop: "0.9rem" }}>
        <p className="iyun-body" dir="rtl">
          <strong className="biur-dh-bold">{par.dibur_hamatchil_he ?? ""} — </strong>
          {par.footnote_he ?? ""}
        </p>
      </div>

      <div className="iyun-actions no-print" dir={dir} style={{ marginTop: "1rem" }}>
        {internalHref && targetMid && (
          <a
            className="kinyan-reveal-btn"
            style={{ padding: "0.25rem 0.7rem", fontSize: "0.78rem", textDecoration: "none" }}
            dir={dir}
            href={internalHref}
            data-nav-mid={targetMid}
          >
            {dict.openInternalMaamar}
          </a>
        )}
        {extHref && (
          <a className="ext-link" dir={dir} href={extHref} target="_blank" rel="noopener noreferrer">
            {openLbl}
          </a>
        )}
        {auditHref && par.verification?.blind_scores?.total !== undefined && (
          <a
            className="subtle-btn"
            dir={dir}
            style={{ fontSize: "0.74rem", padding: "0.2rem 0.55rem" }}
            href={auditHref}
            data-par-audit={auditId}
          >
            {dict.blindReportBtn(par.verification.blind_scores.total)}
          </a>
        )}
        <button
          type="button"
          className="subtle-btn"
          dir={dir}
          style={{ fontSize: "0.74rem", padding: "0.2rem 0.55rem" }}
          data-report-drawer="parallel"
        >
          {dict.reportMistakeItemBtn}
        </button>
      </div>
    </>
  );
});
