import { memo, useMemo, type ReactNode } from "react";
import {
  formatRefUi,
  getUiDir,
  getUiStrings,
  providerLabelUi,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { Citation, CollectiveMotifWitness } from "../../types/corpus.ts";
import { intToGematria, safeHttpUrl } from "../../utils/format.ts";
import { ChainChips } from "../common/ChainChips.tsx";
import {
  handleMaamarChipClick,
  handleSourceChipClick,
} from "../common/chipPopupHandlers.ts";
import { HighlightedExcerpt } from "../common/HighlightedExcerpt.tsx";
import { LabeledHebrewCard } from "../common/LabeledHebrewCard.tsx";
import { SourceLicenseBar } from "../common/SourceLicenseBar.tsx";

export interface CitationDrawerContentProps {
  readonly cit: Citation;
  readonly anchorIdx: number;
}

export const CitationDrawerContent = memo(function CitationDrawerContent({
  cit,
  anchorIdx,
}: CitationDrawerContentProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const sourcesByRef = useAppSelector((s) => s.sourcesByRef);
  const auditsById = useAppSelector((s) => s.auditsById);
  const collectiveMotifsById = useAppSelector((s) => s.collectiveMotifsById);
  const currentMaamarId = useAppSelector((s) => s.currentMaamarId);
  const tocById = useAppSelector((s) => s.tocById);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);
  const normAnchorIdx = anchorIdx > 0 && cit.extra_anchors?.[anchorIdx - 1] ? anchorIdx : 0;
  const activeAnchor =
    normAnchorIdx > 0 ? cit.extra_anchors?.[normAnchorIdx - 1] : cit.source_anchor;
  const activeExtra = normAnchorIdx > 0 ? cit.extra_anchors?.[normAnchorIdx - 1] : undefined;
  const activeRawExcerpt =
    (normAnchorIdx > 0 && activeExtra?.excerpt_he) || cit.canonical_excerpt_he || "";
  const activeQuoteSpans = normAnchorIdx > 0 ? activeExtra?.quote_spans : cit.quote_spans;
  const activeDiyukSpan = !(normAnchorIdx > 0 && activeExtra?.excerpt_he)
    ? cit.diyuk_check?.diyuk_span
    : null;

  const otherAppearances = useMemo(
    () =>
      cit.sefaria_ref !== undefined && cit.sefaria_ref !== ""
        ? (sourcesByRef[cit.sefaria_ref] ?? []).filter((a) => a.maamar_id !== currentMaamarId)
        : [],
    [sourcesByRef, cit.sefaria_ref, currentMaamarId],
  );

  const auditId = cit.verification?.audit_id;
  const audit = auditId ? auditsById[auditId] : undefined;
  const methodBadge =
    cit.verification?.method === "deterministic_ngram"
      ? dict.methodDeterministic
      : dict.methodBlindAgent;

  const motifEntry = cit.motif_id ? collectiveMotifsById[cit.motif_id] : undefined;
  const inlineWitnesses = cit.collective_witnesses ?? [];
  const indexWitnessByRef = new Map<string, CollectiveMotifWitness>();
  for (const w of motifEntry?.witnesses ?? []) {
    if (w.sefaria_ref) indexWitnessByRef.set(w.sefaria_ref, w);
  }
  const mergedAdditionalWitnesses: CollectiveMotifWitness[] = inlineWitnesses.map((cw) => {
    const idxW = cw.sefaria_ref ? indexWitnessByRef.get(cw.sefaria_ref) : undefined;
    const mergedQuoteSpans = idxW?.quote_spans ?? cw.quote_spans;
    return {
      ...idxW,
      ...cw,
      canonical_excerpt_he: idxW?.canonical_excerpt_he || cw.canonical_excerpt_he || "",
      ...(mergedQuoteSpans !== undefined ? { quote_spans: mergedQuoteSpans } : {}),
    };
  });
  const totalWitnessCount = 1 + mergedAdditionalWitnesses.length;
  const motifCrossOccs = (motifEntry?.occurrences ?? []).filter(
    (occ) => !(occ.maamar_id === currentMaamarId && occ.citation_id === cit.citation_id),
  );

  const primaryUrl = safeHttpUrl(cit.source_url || cit.sefaria_url);
  const prov = cit.source_provider || "sefaria";
  const provLbl = prov !== "sefaria" ? providerLabelUi(uiLang, prov) : "";
  const primaryBtnLabel =
    prov === "sefaria"
      ? dict.openFullChapterSefaria
      : dict.openSourceOnProvider(providerLabelUi(uiLang, prov));

  const hasChain = (cit.cited_via?.length ?? 0) > 0 || (cit.chain_children?.length ?? 0) > 0;
  const overlapPct = Math.round((audit?.deterministic_checks?.ngram_jaccard_overlap ?? 0) * 100);

  return (
    <>
      <div
        dir={dir}
        style={{
          marginBottom: "1rem",
          display: "flex",
          gap: "0.4rem",
          alignItems: "center",
          flexWrap: "wrap",
        }}
      >
        <span className="occ-chip" dir="rtl">
          {refUi}
        </span>
        <span className="seg-role-tag" dir={dir}>
          {methodBadge}
        </span>
        {(Boolean(cit.motif_id) || mergedAdditionalWitnesses.length > 0) && (
          <span className="occ-chip era" dir={dir}>
            {dict.collectiveBadgeLabel(totalWitnessCount)}
          </span>
        )}
      </div>

      <div className="iyun-quote" dir="rtl" style={{ fontSize: "1.12rem", lineHeight: 1.85 }}>
        <HighlightedExcerpt
          text={activeRawExcerpt}
          quoteSpans={activeQuoteSpans}
          diyukSpan={activeDiyukSpan}
        />
      </div>

      <div style={{ margin: "0.85rem 0", fontSize: "0.92rem", color: "var(--ink-secondary)" }}>
        <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.2rem" }}>
          {dict.quoteInSmLabel(intToGematria(cit.seg_index), cit.seg_index)}
        </div>
        <div dir="rtl">”{activeAnchor?.exact_text ?? ""}“</div>
      </div>

      {cit.attribution_note_he && (
        <LabeledHebrewCard
          cardClass="yesod-card"
          labelText={dict.identifiedSourcePrefix}
          uiLang={uiLang}
        >
          {cit.attribution_note_he}
        </LabeledHebrewCard>
      )}

      {cit.diyuk_check?.has_verbal_diyuk === true && (
        <div style={{ margin: "0.55rem 0" }} dir={dir}>
          <span
            className={`diyuk-badge${cit.diyuk_check.diyuk_phrase_in_sefaria === true ? " is-verified" : ""}`}
            dir="rtl"
          >
            {cit.diyuk_check.diyuk_phrase_in_sefaria === true ? "✓ " : "⚠ "}
            {dict.verbalDiyukBadge(cit.diyuk_check.diyuk_phrase_he || "")}
          </span>
        </div>
      )}

      {cit.diyuk_check?.girsa_variant_note_he && (
        <LabeledHebrewCard
          cardClass="kinyan-prompt-banner"
          labelText={dict.girsaBannerPrefix}
          uiLang={uiLang}
        >
          {cit.diyuk_check.girsa_variant_note_he}
        </LabeledHebrewCard>
      )}

      {hasChain && (
        <div className="drawer-box">
          <ChainChips citation={cit} uiLang={uiLang} interactive />
        </div>
      )}

      {primaryUrl ? (
        <div
          dir={dir}
          style={{
            margin: "1.1rem 0",
            display: "flex",
            alignItems: "center",
            gap: "0.55rem",
            flexWrap: "wrap",
          }}
        >
          {provLbl && (
            <span className="heara-provider-tag" dir={dir} style={{ marginInlineEnd: "0.5rem" }}>
              {provLbl}
            </span>
          )}
          <a
            className="kinyan-reveal-btn ext-link"
            dir={dir}
            href={primaryUrl}
            target="_blank"
            rel="noopener noreferrer"
          >
            {primaryBtnLabel}
          </a>
        </div>
      ) : provLbl ? (
        <div dir={dir} style={{ margin: "1.1rem 0" }}>
          <span className="heara-provider-tag" dir={dir} style={{ marginInlineEnd: "0.5rem" }}>
            {provLbl}
          </span>
        </div>
      ) : null}

      <SourceLicenseBar item={cit} uiLang={uiLang} />

      <div className="drawer-report-row no-print" dir={dir}>
        <button type="button" className="subtle-btn" data-report-drawer="citation">
          {dict.reportMistakeItemBtn}
        </button>
      </div>

      {mergedAdditionalWitnesses.length > 0 && (
        <div style={{ marginTop: "1.25rem", borderTop: "1px solid var(--border-subtle)", paddingTop: "1rem" }}>
          <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.6rem" }}>
            {dict.additionalWitnessesLabel(mergedAdditionalWitnesses.length)}
          </div>
          <div className="collective-witness-list">
            {mergedAdditionalWitnesses.map((w, idx) => {
              const wRefUi = formatRefUi(w.sefaria_ref, w.display_ref_he);
              const relKey = w.relation_to_primary ?? "";
              const relLbl =
                relKey && relKey in dict.motifRelations
                  ? dict.motifRelations[relKey as keyof typeof dict.motifRelations]
                  : relKey;
              const wProv = w.source_provider || "sefaria";
              const wUrl = safeHttpUrl(w.source_url || w.sefaria_url);
              const wExcerpt = w.canonical_excerpt_he || "";
              return (
                <div key={`${wRefUi}-${String(idx)}`} className="collective-witness-card">
                  <div className="collective-witness-head">
                    <span className="collective-witness-ref" dir="rtl">
                      {wRefUi}
                    </span>
                    <div className="collective-witness-meta" dir={dir}>
                      {w.era_year !== undefined && w.era_year !== 0 && (
                        <span className="occ-chip era" dir="ltr">
                          {String(w.era_year)}
                        </span>
                      )}
                      {relLbl && (
                        <span className="seg-role-tag" dir={dir}>
                          {relLbl}
                        </span>
                      )}
                      {wProv !== "sefaria" && (
                        <span className="heara-provider-tag" dir={dir}>
                          {providerLabelUi(uiLang, wProv)}
                        </span>
                      )}
                    </div>
                  </div>
                  {w.note_he && (
                    <div className="collective-witness-note" dir="rtl">
                      {w.note_he}
                    </div>
                  )}
                  {wExcerpt && (
                    <details className="collective-witness-details">
                      <summary dir={dir}>{dict.showExcerptLabel}</summary>
                      <div className="iyun-quote collective-witness-excerpt" dir="rtl">
                        <HighlightedExcerpt text={wExcerpt} quoteSpans={w.quote_spans} />
                      </div>
                    </details>
                  )}
                  {wUrl && (
                    <div style={{ marginTop: "0.35rem" }} dir={dir}>
                      <a className="ext-link" href={wUrl} target="_blank" rel="noopener noreferrer">
                        {wProv === "sefaria"
                          ? dict.openInSefaria
                          : dict.openSourceOnProvider(providerLabelUi(uiLang, wProv))}
                      </a>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {motifCrossOccs.length > 0 && (
        <div style={{ marginTop: "1.25rem", borderTop: "1px solid var(--border-subtle)", paddingTop: "1rem" }}>
          <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.55rem" }}>
            {dict.motifCrossYearsLabel(motifCrossOccs.length)}
          </div>
          <div className="locus-chips">
            {motifCrossOccs.map((occ, idx) => {
              const te = tocById[occ.maamar_id];
              const secLbl = te
                ? sectionTitleUi(uiLang, te.section_id ?? "", occ.section_title_he)
                : occ.section_title_he;
              const yrLbl = yearDisplayUi(uiLang, occ.year_he, occ.year_numeric ?? te?.year_numeric);
              const href = actions.buildMaamarUrl
                ? actions.buildMaamarUrl(occ.maamar_id, {
                    seg: occ.seg_index,
                    footnote: occ.citation_id ?? null,
                  })
                : `/maamar/${encodeURIComponent(occ.maamar_id)}/${String(occ.seg_index)}`;
              const chipMeta = `${secLbl} · ${yrLbl}`;
              return (
                <a
                  key={`${occ.maamar_id}-${String(occ.seg_index)}-${String(idx)}`}
                  className="locus-chip"
                  href={href}
                  aria-haspopup="dialog"
                  onClick={(e) => {
                    handleMaamarChipClick(e, {
                      id: `cit-motif:${occ.maamar_id}:${String(occ.seg_index)}`,
                      maamarId: occ.maamar_id,
                      labelHe: occ.maamar_header_he,
                      subLabelHe: chipMeta,
                      segIndex: occ.seg_index,
                      href,
                      biurNoteHe: occ.cue_he,
                    });
                  }}
                >
                  <div className="chip-meta-en" dir={dir}>
                    {chipMeta}
                  </div>
                  <div dir="rtl">
                    <strong>{occ.maamar_header_he}</strong> — {occ.cue_he ?? ""}
                  </div>
                </a>
              );
            })}
          </div>
        </div>
      )}

      {(cit.quoted_in_witnesses?.length ?? 0) > 0 && (
        <div style={{ marginTop: "1rem", borderTop: "1px solid var(--border-subtle)", paddingTop: "0.85rem" }}>
          <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.45rem" }}>
            {dict.quotedInWitnessesLabel}
          </div>
          <div className="collective-witness-list">
            {cit.quoted_in_witnesses?.map((qw, idx) => (
              <button
                key={`${qw.sefaria_ref}-${String(idx)}`}
                type="button"
                className="provider-pill is-interactive"
                aria-haspopup="dialog"
                dir={dir}
                onClick={(e) => {
                  handleSourceChipClick(e, {
                    id: `quoted-in:${qw.sefaria_ref}`,
                    labelHe: qw.display_he,
                    sefariaRef: qw.sefaria_ref,
                    biurNoteHe: qw.relationship_note_he,
                  });
                }}
              >
                <strong>{qw.display_he}</strong>
                {qw.relationship_note_he ? <span> · {qw.relationship_note_he}</span> : null}
              </button>
            ))}
          </div>
        </div>
      )}

      {(cit.expounding_sources?.length ?? 0) > 0 && (
        <div style={{ marginTop: "1.25rem", borderTop: "1px solid var(--border-subtle)", paddingTop: "1rem" }}>
          <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.55rem" }}>
            {dict.expoundingSourcesLabel(cit.expounding_sources?.length ?? 0)}
          </div>
          <div className="collective-witness-list">
            {cit.expounding_sources?.map((exp, idx) => {
              const eUrl = safeHttpUrl(exp.sefaria_url);
              const badge =
                exp.relationship_tier === "primary_expounder"
                  ? dict.expounderPrimaryBadge
                  : dict.expounderParallelBadge;
              return (
                <div key={`${exp.sefaria_ref}-${String(idx)}`} className="collective-witness-card">
                  <div className="collective-witness-head">
                    <span className="collective-witness-ref" dir="rtl">
                      {exp.display_he}
                    </span>
                    <div className="collective-witness-meta" dir={dir}>
                      <span className="seg-role-tag" dir={dir}>
                        {badge}
                      </span>
                      {exp.angle_label_he ? (
                        <span className="occ-chip era" dir="rtl">
                          {exp.angle_label_he}
                        </span>
                      ) : null}
                    </div>
                  </div>
                  {exp.one_line_note_he ? (
                    <div className="collective-witness-note" dir="rtl">
                      {exp.one_line_note_he}
                    </div>
                  ) : null}
                  {exp.excerpt_he ? (
                    <details className="collective-witness-details">
                      <summary dir={dir}>{dict.showExcerptLabel}</summary>
                      <div className="iyun-quote collective-witness-excerpt" dir="rtl">
                        {exp.excerpt_he}
                      </div>
                    </details>
                  ) : null}
                  {eUrl ? (
                    <div style={{ marginTop: "0.35rem" }} dir={dir}>
                      <a className="ext-link" href={eUrl} target="_blank" rel="noopener noreferrer">
                        {dict.openInSefaria}
                      </a>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {otherAppearances.length > 0 && (
        <div style={{ marginTop: "1.4rem", borderTop: "1px solid var(--border-subtle)", paddingTop: "1rem" }}>
          <div dir={dir} style={{ fontWeight: 700, marginBottom: "0.55rem" }}>
            {dict.otherAppearancesLabel(otherAppearances.length)}
            {cit.angle_label_he ? (
              <span className="occ-chip era" style={{ marginInlineStart: "0.5rem" }} dir="rtl">
                {cit.angle_label_he}
              </span>
            ) : null}
          </div>
          {(() => {
            const curAid = cit.angle_id ?? "";
            const sortedApps = [...otherAppearances].sort((x, y) => {
              const xSame = curAid !== "" && x.angle_id === curAid ? 0 : 1;
              const ySame = curAid !== "" && y.angle_id === curAid ? 0 : 1;
              if (xSame !== ySame) return xSame - ySame;
              return (x.angle_label_he ?? "").localeCompare(y.angle_label_he ?? "");
            });
            const hasAngles = curAid !== "" && sortedApps.some((a) => (a.angle_id ?? "") !== "");
            const sameApps = hasAngles ? sortedApps.filter((a) => a.angle_id === curAid) : sortedApps;
            const otherApps = hasAngles ? sortedApps.filter((a) => a.angle_id !== curAid) : [];
            const renderAppChip = (a: (typeof otherAppearances)[number], idx: number): ReactNode => {
              const te = tocById[a.maamar_id];
              const secLbl = te
                ? sectionTitleUi(uiLang, te.section_id ?? "", a.section_title_he ?? "")
                : (a.section_title_he ?? "");
              const yrLbl = yearDisplayUi(uiLang, a.year_he ?? "", te?.year_numeric);
              const href = actions.buildMaamarUrl
                ? actions.buildMaamarUrl(a.maamar_id, { seg: a.seg_index })
                : `/maamar/${encodeURIComponent(a.maamar_id)}/${String(a.seg_index)}`;
              const chipMeta = `${secLbl} · ${yrLbl}${a.angle_label_he && a.angle_id !== curAid ? ` · ${a.angle_label_he}` : ""}`;
              return (
                <a
                  key={`${a.maamar_id}-${String(a.seg_index)}-${String(idx)}`}
                  className="locus-chip"
                  href={href}
                  aria-haspopup="dialog"
                  onClick={(e) => {
                    handleMaamarChipClick(e, {
                      id: `cit-other:${a.maamar_id}:${String(a.seg_index)}`,
                      maamarId: a.maamar_id,
                      labelHe: a.maamar_header_he ?? a.maamar_id,
                      subLabelHe: chipMeta,
                      segIndex: a.seg_index,
                      href,
                    });
                  }}
                >
                  <div className="chip-meta-en" dir={dir}>
                    {chipMeta}
                  </div>
                  <div dir="rtl">{a.maamar_header_he}</div>
                </a>
              );
            };
            return (
              <>
                {hasAngles && sameApps.length > 0 && (
                  <div dir={dir} style={{ fontSize: "0.82rem", fontWeight: 600, marginBottom: "0.35rem" }}>
                    {dict.sameAngleGroupLabel}
                    {cit.angle_label_he ? `: ${cit.angle_label_he}` : ""}
                  </div>
                )}
                <div className="locus-chips">{sameApps.map(renderAppChip)}</div>
                {otherApps.length > 0 && (
                  <>
                    <div
                      dir={dir}
                      style={{ fontSize: "0.82rem", fontWeight: 600, margin: "0.7rem 0 0.35rem" }}
                    >
                      {dict.otherAnglesGroupLabel}
                    </div>
                    <div className="locus-chips">{otherApps.map(renderAppChip)}</div>
                  </>
                )}
              </>
            );
          })()}
        </div>
      )}

      {audit && (
        <div
          style={{
            marginTop: "1.4rem",
            borderTop: "1px solid var(--border-subtle)",
            paddingTop: "1rem",
            fontSize: "0.84rem",
            color: "var(--ink-muted)",
          }}
        >
          <div dir={dir} style={{ fontWeight: 700 }}>
            {dict.auditReceiptHeader(audit.audit_id)}
          </div>
          <div dir={dir}>
            {cit.source_provider && cit.source_provider !== "sefaria"
              ? dict.auditDetChecksExternal(providerLabelUi(uiLang, cit.source_provider), overlapPct)
              : dict.auditDetChecks(overlapPct)}
          </div>
          {audit.blind_agent_evaluation && (
            <div style={{ marginTop: "0.35rem" }}>
              <div dir={dir} style={{ fontWeight: 600 }}>
                {dict.auditIndepSummary}
              </div>
              <div dir="rtl">{audit.blind_agent_evaluation.independent_target_claim_he}</div>
            </div>
          )}
        </div>
      )}
    </>
  );
});
