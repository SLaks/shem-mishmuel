import type { ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { useAppSelector } from "../../state/appBridge.ts";
import { safeHttpUrl } from "../../utils/format.ts";

export function ProvenanceModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  if (!manifest) return null;

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";
  const vs = manifest.verification_summary;
  const prov = manifest.provenance;

  const disclosureText = isEn
    ? "Digital Study Edition: Synthesized titles, route-map introductions, difficulty maps, segment elucidations, indexes, and Chassidic parallels were authored with AI subagents and verified against a local Sefaria database by an isolated stateless Context-Free Verification Agent (Blind Mashgiach) calibrated with negative Canary Decoys. Any unconfirmed references are explicitly marked with ○."
    : (prov?.ai_disclosure_he ?? "");

  const primarySourceLine = isEn
    ? dict.modalPrimarySourceVal
    : `${prov?.primary_source ?? ""} (${prov?.license_note ?? ""})`;
  const nikudLine = isEn ? dict.modalNikudVal : (prov?.nikud_pipeline ?? "");
  const sourceLicenses = prov?.source_licenses ?? [];

  return (
    <>
      <p dir={dir}>{disclosureText}</p>
      <div className="yesod-card" dir={dir} style={{ margin: "1rem 0" }}>
        <strong>{dict.modalSourceLicense}</strong>
        <br />
        {primarySourceLine}
        <br />
        <strong>{dict.modalNikudEngine}</strong> {nikudLine}
      </div>

      {sourceLicenses.length > 0 && (
        <div style={{ margin: "1rem 0" }}>
          <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.45rem" }}>
            {dict.modalSourceLicensesHeading}
          </div>
          <div className="license-attribution-list">
            {sourceLicenses.map((sl) => {
              const nm = isEn ? sl.name_en || sl.name_he : sl.name_he || sl.name_en;
              const sum = isEn
                ? sl.license_summary_en || sl.license_summary_he
                : sl.license_summary_he || sl.license_summary_en;
              const lUrl = safeHttpUrl(sl.license_url);
              const aUrl = safeHttpUrl(sl.attribution_url);
              const bkEntries: readonly [string, number][] = sl.license_breakdown
                ? Object.entries(sl.license_breakdown)
                : [];
              return (
                <div key={sl.provider_id} className="license-attribution-card" dir={dir}>
                  <div className="license-attribution-head">
                    <strong>{nm}</strong>
                    <span className="seg-role-tag">{dict.modalSourceItemsCount(sl.item_count)}</span>
                  </div>
                  <div className="license-attribution-summary">{sum}</div>
                  {bkEntries.length > 0 && (
                    <div className="license-breakdown-row" dir="ltr">
                      {bkEntries.map(([k, v]) => (
                        <span key={k} className="source-license-chip">
                          {k}: {v.toLocaleString()}
                        </span>
                      ))}
                    </div>
                  )}
                  <div className="license-attribution-links">
                    {lUrl && (
                      <a className="ext-link" href={lUrl} target="_blank" rel="noopener noreferrer">
                        {dict.licensePrefix} ↗
                      </a>
                    )}
                    {aUrl && (
                      <a className="ext-link" href={aUrl} target="_blank" rel="noopener noreferrer">
                        {nm} ↗
                      </a>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="hearot-two-col" dir={dir} style={{ marginTop: "1rem" }}>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statTotalMaamarim}</strong> {vs.total_maamarim}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statTotalSegments}</strong> {vs.total_segments}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statLocalDbSegs}</strong> {vs.local_db_indexed_segments.toLocaleString()}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statDetCitations}</strong> {vs.citations_verified_deterministic}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statBlindCitations}</strong> {vs.citations_verified_blind_agent}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statUnavailableCitations}</strong> {vs.citations_unconfirmed_marked}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statBlindParallels}</strong> {vs.parallels_verified_blind_agent}
          {vs.parallels_tier1_iyun !== undefined
            ? ` (${String(vs.parallels_tier1_iyun)} / ${String(vs.parallels_tier2_ayen_od ?? 0)})`
            : ""}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statRejectedParallels}</strong> {vs.parallels_rejected_by_verifier}
        </div>
        <div className="heara-item" dir={dir}>
          <strong>{dict.statVerifiedThemes}</strong> {vs.themes_verified_blind_agent}
        </div>
      </div>
    </>
  );
}
