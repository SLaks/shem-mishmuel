import { memo, type ReactNode } from "react";
import {
  CATEGORY_LABELS,
  CITATION_MODE_LABELS,
  PROVIDER_CHECK_STATUS_LABELS,
  USAGE_ROLE_LABELS,
  enumLabelUi,
  getUiDir,
  getUiStrings,
  providerLabelUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Citation, UnresolvedEntry, UnresolvedSearchLink } from "../../types/corpus.ts";
import { formatHebrewYearDisplay, safeHttpUrl } from "../../utils/format.ts";
import { ChainChips } from "../common/ChainChips.tsx";

function fallbackSearchLinksForCit(cit: Citation): readonly UnresolvedSearchLink[] {
  const q = (cit.display_ref_he || "").trim();
  if (!q) return [];
  const enc = encodeURIComponent(q);
  return [
    {
      provider: "sefaria",
      label_he: "חפש בספריא",
      label_en: "Search Sefaria",
      url: `https://www.sefaria.org/search?q=${enc}`,
    },
    {
      provider: "wikisource_he",
      label_he: "חפש בויקיטקסט",
      label_en: "Search Hebrew Wikisource",
      url: `https://he.wikisource.org/w/index.php?search=${enc}`,
    },
    {
      provider: "web_search",
      label_he: "חיפוש בגוגל",
      label_en: "Google Search",
      url: `https://www.google.com/search?q=${encodeURIComponent(`"${q}"`)}`,
    },
  ];
}

function UnavailableContextExcerpt({
  contextHe,
  anchorHe,
}: {
  readonly contextHe: string;
  readonly anchorHe: string;
}): ReactNode {
  if (!contextHe) return null;
  if (anchorHe) {
    const idx = contextHe.indexOf(anchorHe);
    if (idx >= 0) {
      return (
        <>
          {contextHe.slice(0, idx)}
          <mark className="unavailable-anchor-hl">{contextHe.slice(idx, idx + anchorHe.length)}</mark>
          {contextHe.slice(idx + anchorHe.length)}
        </>
      );
    }
  }
  return contextHe;
}

export interface UnavailableCitationContentProps {
  readonly cit: Citation;
  readonly unres: UnresolvedEntry | null;
}

export const UnavailableCitationContent = memo(function UnavailableCitationContent({
  cit,
  unres,
}: UnavailableCitationContentProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);
  const unresolvedBySourceKey = useAppSelector((s) => s.unresolvedBySourceKey);
  const auditsById = useAppSelector((s) => s.auditsById);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";
  const actions = getAppBridgeActions();

  const detailText = isEn
    ? unres?.unavailability_detail_en || dict.unavailFallbackDetail
    : unres?.unavailability_detail_he || dict.unavailFallbackDetail;

  const anchorText = (cit.source_anchor?.exact_text || "").trim();
  const contextHe = (unres?.surrounding_context_he || anchorText).trim();

  const workLabel = unres?.work_title_he || cit.display_ref_he || "";
  const locusLabel = unres?.locator_he || "";
  const authorLabel = unres?.author_or_tradition_he || "";
  const catLabel = enumLabelUi(uiLang, CATEGORY_LABELS, unres?.category || cit.category);
  const modeLabel = enumLabelUi(uiLang, CITATION_MODE_LABELS, unres?.citation_mode || cit.citation_mode);
  const roleLabel = enumLabelUi(uiLang, USAGE_ROLE_LABELS, unres?.usage_role || cit.usage_role);
  const reqRefs = (
    (unres?.requested_refs?.length ?? 0) > 0
      ? (unres?.requested_refs ?? [])
      : cit.sefaria_ref
        ? [cit.sefaria_ref]
        : []
  ).filter(Boolean);
  const catalogId = unres?.unresolved_id || cit.unresolved_source_id || `unres-${cit.citation_id}`;

  const rawMetaRows: readonly (readonly [string, string, "ltr" | "rtl", boolean])[] = [
    [dict.unavailMetaWork, workLabel, "rtl", false],
    [dict.unavailMetaLocus, locusLabel, "rtl", false],
    [dict.unavailMetaAuthor, authorLabel, "rtl", false],
    [dict.unavailMetaCategory, catLabel, dir, false],
    [dict.unavailMetaMode, modeLabel, dir, false],
    [dict.unavailMetaRole, roleLabel, dir, false],
    [dict.unavailMetaRequestedRefs, reqRefs.join(" · "), "ltr", true],
    [dict.unavailMetaCatalogId, catalogId, "ltr", true],
  ];
  const metaRows = rawMetaRows.filter(([, val]) => Boolean(val.trim()));

  const notesList = [
    unres?.attribution_note_he,
    unres?.girsa_variant_note_he || cit.diyuk_check?.girsa_variant_note_he,
    unres?.diyuk_phrase_he ? `${dict.girsaBannerPrefix} ${unres.diyuk_phrase_he}` : "",
  ].filter((x): x is string => Boolean(x?.trim()));

  const checkedProviders = unres?.checked_providers ?? [];
  const leads = unres?.candidate_leads ?? [];
  const searchLinks =
    unres?.search_links && unres.search_links.length > 0
      ? unres.search_links
      : fallbackSearchLinksForCit(cit);

  const otherEntriesMap = new Map<string, UnresolvedEntry>();
  if (unres?.source_key) {
    const entries = unresolvedBySourceKey[unres.source_key] ?? [];
    for (const o of entries) {
      if (o.maamar_id && o.maamar_id !== currentMaamarId && !otherEntriesMap.has(o.maamar_id)) {
        otherEntriesMap.set(o.maamar_id, o);
      }
    }
  }
  const otherEntries = Array.from(otherEntriesMap.values());
  const auditId = cit.verification?.audit_id;
  const audit = auditId ? auditsById[auditId] : undefined;

  const hasChain = (cit.cited_via?.length ?? 0) > 0 || (cit.chain_children?.length ?? 0) > 0;
  const summaryBody = unres?.step_summary_he || unres?.biur_excerpt_he || "";

  return (
    <>
      <div className="unavailable-source-banner" dir={dir}>
        <div className="unavailable-source-banner-title">
          <span aria-hidden="true">○</span>
          <span>{dict.unavailBannerHeading}</span>
        </div>
        <p className="unavailable-source-banner-desc">{detailText}</p>
      </div>

      {contextHe && (
        <div className="drawer-box">
          <h4 dir={dir}>{dict.unavailContextLabel(cit.seg_index)}</h4>
          <div className="unavailable-context-box" dir="rtl">
            <UnavailableContextExcerpt contextHe={contextHe} anchorHe={anchorText} />
          </div>
        </div>
      )}

      <div className="drawer-box">
        <h4 dir={dir}>{dict.unavailMetaHeading}</h4>
        <div className="unavailable-meta-grid">
          {metaRows.map(([label, val, valDir, isCode]) => (
            <div key={label} className="unavailable-meta-row" dir={dir}>
              <span className="unavailable-meta-k">{label}</span>
              <span className="unavailable-meta-v" dir={valDir}>
                {isCode ? <code className="unavailable-code">{val}</code> : val}
              </span>
            </div>
          ))}
        </div>
      </div>

      {summaryBody && (
        <div className="drawer-box">
          <h4 dir={dir}>{unres?.step_summary_he ? dict.unavailStepLabel : dict.unavailBiurLabel}</h4>
          <div
            dir="rtl"
            style={{
              fontFamily: "var(--font-biur)",
              fontSize: "0.98rem",
              lineHeight: 1.68,
              color: "var(--ink-secondary)",
            }}
          >
            {summaryBody}
          </div>
        </div>
      )}

      {notesList.length > 0 && (
        <div className="drawer-box">
          <h4 dir={dir}>{dict.unavailNotesLabel}</h4>
          {notesList.map((n, idx) => (
            <div key={`${n.slice(0, 24)}-${String(idx)}`} dir="rtl" style={{ marginTop: "0.3rem", color: "var(--ink-secondary)" }}>
              {n}
            </div>
          ))}
        </div>
      )}

      {hasChain && (
        <div className="drawer-box">
          <ChainChips citation={cit} uiLang={uiLang} interactive />
        </div>
      )}

      {checkedProviders.length > 0 && (
        <div className="drawer-box">
          <h4 dir={dir}>{dict.unavailProvidersLabel}</h4>
          <div className="unavailable-providers-list">
            {checkedProviders.map((cp, idx) => (
              <div key={`${cp.provider}-${String(idx)}`} className="provider-pill" dir={dir}>
                <strong>{providerLabelUi(uiLang, cp.provider)}</strong>
                <span className="provider-pill-status">
                  · {enumLabelUi(uiLang, PROVIDER_CHECK_STATUS_LABELS, cp.status)}
                </span>
                {cp.query && (
                  <span className="provider-pill-query">
                    · <bdi dir="auto">{cp.query}</bdi>
                  </span>
                )}
                {cp.detail && <span className="provider-pill-detail"> ({cp.detail})</span>}
              </div>
            ))}
          </div>
        </div>
      )}

      {leads.length > 0 && (
        <details className="unavailable-leads-details">
          <summary dir={dir}>{dict.unavailLeadsToggle(leads.length)}</summary>
          <p className="unavailable-leads-disclaimer" dir={dir}>
            {dict.unavailLeadsDisclaimer}
          </p>
          <div className="unavailable-leads-list">
            {leads.map((ld, idx) => {
              const lUrl = safeHttpUrl(ld.url);
              const pct = Math.round((ld.overlap ?? 0) * 100);
              const refText = ld.ref || ld.ref_he || "";
              return (
                <div key={`${refText}-${String(idx)}`} className="unavailable-lead-item">
                  <div
                    dir={dir}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "baseline",
                      gap: "0.5rem",
                      flexWrap: "wrap",
                    }}
                  >
                    <span className="provider-pill">
                      {providerLabelUi(uiLang, ld.provider)} · {pct}%
                    </span>
                    {lUrl ? (
                      <a className="ext-link" dir="ltr" href={lUrl} target="_blank" rel="noopener noreferrer">
                        {refText} ↗
                      </a>
                    ) : (
                      <span dir="ltr">{refText}</span>
                    )}
                  </div>
                  {ld.excerpt_preview_he && (
                    <div
                      dir="rtl"
                      style={{
                        fontFamily: "var(--font-makor)",
                        marginTop: "0.35rem",
                        fontSize: "0.86rem",
                        color: "var(--ink-muted)",
                      }}
                    >
                      {ld.excerpt_preview_he}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </details>
      )}

      {(cit.quoted_in_witnesses?.length ?? 0) > 0 && (
        <div className="drawer-box">
          <h4 dir={dir}>{dict.quotedInWitnessesLabel}</h4>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
            {cit.quoted_in_witnesses?.map((qw, idx) => (
              <div key={`${qw.sefaria_ref}-${String(idx)}`} className="provider-pill" dir={dir}>
                <strong>{qw.display_he}</strong>
                {qw.relationship_note_he ? <span> · {qw.relationship_note_he}</span> : null}
              </div>
            ))}
          </div>
        </div>
      )}

      {searchLinks.length > 0 && (
        <div className="drawer-box">
          <h4 dir={dir}>{dict.unavailSearchLabel}</h4>
          <div className="unavailable-search-links">
            {searchLinks.map((sl) => {
              const sUrl = safeHttpUrl(sl.url);
              if (!sUrl) return null;
              const lbl = isEn ? sl.label_en || sl.label_he : sl.label_he || sl.label_en;
              return (
                <a
                  key={`${sl.provider}-${sUrl}`}
                  className="unavailable-search-link ext-link"
                  dir={dir}
                  href={sUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {lbl} ↗
                </a>
              );
            })}
          </div>
        </div>
      )}

      {otherEntries.length > 0 && (
        <div className="drawer-box">
          <h4 dir={dir}>{dict.unavailOtherAppearances(otherEntries.length)}</h4>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem", marginTop: "0.4rem" }}>
            {otherEntries.map((o) => {
              const href = actions.buildMaamarUrl
                ? actions.buildMaamarUrl(o.maamar_id, { seg: o.seg_index })
                : `/maamar/${encodeURIComponent(o.maamar_id)}/${String(o.seg_index)}`;
              return (
                <a key={o.maamar_id} className="heara-item" href={href}>
                  <div dir="rtl" style={{ fontWeight: 600 }}>
                    {o.maamar_header_he}
                  </div>
                  <div dir="rtl" style={{ fontSize: "0.82rem", color: "var(--ink-muted)" }}>
                    {o.section_title_he} · {formatHebrewYearDisplay(o.year_he)}
                  </div>
                </a>
              );
            })}
          </div>
        </div>
      )}

      {audit && (
        <div className="drawer-box" style={{ marginTop: "0.75rem", borderColor: "var(--unavail-border)" }}>
          <h4 dir={dir}>{dict.auditReceiptHeader(audit.audit_id)}</h4>
          <div dir={dir}>{dict.auditDetChecksUnavailable}</div>
        </div>
      )}

      <div className="drawer-report-row no-print" dir={dir}>
        <button type="button" className="subtle-btn" data-report-drawer="citation">
          {dict.reportMistakeItemBtn}
        </button>
      </div>
    </>
  );
});
