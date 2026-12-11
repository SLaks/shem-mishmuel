import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { useAppSelector } from "../../state/appBridge.ts";

export const AuditDrawerContent = memo(function AuditDrawerContent({ auditId }: { readonly auditId: string }): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const auditsById = useAppSelector((s) => s.auditsById);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const audit = auditsById[auditId];

  if (!audit) {
    return <p dir={dir}>{dict.auditVerifiedFallback(auditId)}</p>;
  }

  const ev = audit.blind_agent_evaluation;
  const sc = ev?.scores ?? ev?.blind_scores;

  return (
    <>
      <div className="yesod-card" dir={dir} style={{ marginBottom: "1rem" }}>
        <strong>{dict.auditIdLabel}</strong> {audit.audit_id}
        <br />
        <strong>{dict.auditIsolationTitle}</strong> {dict.auditIsolationBody}
      </div>

      {ev?.independent_source_claim_he && (
        <div style={{ marginBottom: "0.85rem" }}>
          <div dir={dir} style={{ fontWeight: 700 }}>
            {dict.auditBlindSourceClaim}
          </div>
          <div dir="rtl">{ev.independent_source_claim_he}</div>
        </div>
      )}

      {ev?.independent_target_claim_he && (
        <div style={{ marginBottom: "0.85rem" }}>
          <div dir={dir} style={{ fontWeight: 700 }}>
            {dict.auditBlindTargetClaim}
          </div>
          <div dir="rtl">{ev.independent_target_claim_he}</div>
        </div>
      )}

      {sc !== undefined && (
        <div className="avodah-card" dir={dir}>
          <strong>{dict.auditScoreTitle(sc.total)}</strong>
          <br />
          {dict.auditScoreBreakdown(sc.shared_anchor, sc.conceptual_depth, sc.pedagogical_value)}
        </div>
      )}

      {ev?.notes && (
        <p dir="rtl" style={{ color: "var(--ink-muted)", fontSize: "0.9rem" }}>
          {ev.notes}
        </p>
      )}
    </>
  );
});
