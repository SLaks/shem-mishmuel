import { memo, type ReactNode } from "react";
import {
  PATHWAY_ROLE_LABELS_EN,
  formatHebrewYearDisplay,
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { intToGematria } from "../../utils/format.ts";
import { LabeledHebrewCard } from "../common/LabeledHebrewCard.tsx";

export const ThemesView = memo(function ThemesView(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const themes = useAppSelector((s) => s.themes);
  const themesById = useAppSelector((s) => s.themesById);
  const tocById = useAppSelector((s) => s.tocById);
  const focusedThemeId = useAppSelector((s) => s.focusedThemeId);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  return (
    <>
      <header className="index-hero" dir={dir}>
        <h2 dir={dir}>{dict.themesHeroTitle}</h2>
        <p dir={dir}>{dict.themesHeroSub}</p>
      </header>
      <div id="themes-content" className="themes-grid">
        {themes === null ? (
          <div className="loading-state" dir={dir}>
            {dict.loadingCorpus}
          </div>
        ) : (
          themes.themes.map((thm) => {
          const isFocused =
            focusedThemeId !== null &&
            (focusedThemeId === thm.theme_id ||
              (thm.legacy_theme_ids?.includes(focusedThemeId) ?? false));
          const coherenceScore = thm.verification?.coherence_score;
          const chronoNote = formatHebrewYearDisplay(thm.chronological_evolution_note_he ?? "");

          return (
            <section
              key={thm.theme_id}
              id={`theme-${thm.theme_id}`}
              className={`theme-constellation-card${isFocused ? " is-focused-theme" : ""}`}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "0.5rem",
                  flexWrap: "wrap",
                  marginBottom: "0.55rem",
                }}
              >
                <span className="occ-chip" dir={dir}>
                  {dict.themeBadgeCount(thm.study_pathway.length)}
                </span>
                {coherenceScore !== undefined && (
                  <span className="occ-chip era" dir={dir}>
                    {dict.themeCoherenceBadge(Math.round(coherenceScore * 100))}
                  </span>
                )}
              </div>

              <h3 dir="rtl" style={{ marginTop: 0, marginBottom: "0.6rem" }}>
                <a
                  className="theme-title-link"
                  href={
                    actions.buildThemesUrl?.(thm.theme_id) ??
                    `/themes/${thm.theme_id}`
                  }
                >
                  {thm.title_he}
                </a>
              </h3>

              <LabeledHebrewCard
                cardClass="kushya-card"
                labelText={dict.themeCoreQuestion}
                uiLang={uiLang}
              >
                {thm.core_question_he}
              </LabeledHebrewCard>

              <p
                className="glossary-def"
                dir="rtl"
                style={{ marginTop: "0.7rem", marginBottom: "0.7rem" }}
              >
                {thm.executive_synthesis_he}
              </p>

              {chronoNote !== "" && (
                <LabeledHebrewCard
                  cardClass="avodah-card"
                  labelText={dict.themeChronoEvolution}
                  uiLang={uiLang}
                >
                  {chronoNote}
                </LabeledHebrewCard>
              )}

              {(thm.exemplars?.length ?? 0) > 0 && (
                <div
                  className="theme-exemplars-row"
                  dir={dir}
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    alignItems: "center",
                    gap: "0.4rem",
                    marginTop: "0.6rem",
                  }}
                >
                  <span className="card-inline-label" style={{ marginBottom: 0 }}>
                    {dict.themeExemplarsLead}
                  </span>
                  {(thm.exemplars ?? []).map((ex) => (
                    <span
                      key={`${thm.theme_id}-ex-${ex.section_id}`}
                      className="occ-chip"
                      dir="rtl"
                    >
                      {sectionTitleUi(uiLang, ex.section_id, ex.section_title_he)} ({String(ex.maamar_ids.length)})
                    </span>
                  ))}
                </div>
              )}

              {(() => {
                const resolvedTwins = (thm.contrasts_with ?? [])
                  .map((twinId) => themesById[twinId])
                  .filter((t): t is NonNullable<typeof t> => t !== undefined);
                if (resolvedTwins.length === 0) return null;
                return (
                  <div
                    className="theme-contrasts-row"
                    dir={dir}
                    style={{
                      display: "flex",
                      flexWrap: "wrap",
                      alignItems: "center",
                      gap: "0.4rem",
                      marginTop: "0.55rem",
                    }}
                  >
                    <span className="card-inline-label" style={{ marginBottom: 0 }}>
                      {dict.themeContrastiveLead}
                    </span>
                    {resolvedTwins.map((twin) => {
                      const twinHref =
                        actions.buildThemesUrl?.(twin.theme_id) ?? `/themes/${twin.theme_id}`;
                      return (
                        <a
                          key={`${thm.theme_id}-contrast-${twin.theme_id}`}
                          className="pill-filter"
                          href={twinHref}
                          dir="rtl"
                        >
                          {twin.title_he}
                        </a>
                      );
                    })}
                  </div>
                );
              })()}

              {thm.study_pathway.length > 0 && (() => {
                const firstStep = thm.study_pathway[0];
                const firstHref =
                  firstStep !== undefined
                    ? (actions.buildMaamarUrl?.(firstStep.maamar_id) ??
                      `/maamar/${firstStep.maamar_id}`)
                    : "";
                return (
                <div style={{ marginTop: "0.85rem" }}>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.5rem",
                      flexWrap: "wrap",
                      marginBottom: "0.45rem",
                    }}
                  >
                    <div className="card-inline-label" dir={dir} style={{ marginBottom: 0 }}>
                      {dict.themePathwayHeading}
                    </div>
                    {firstStep !== undefined && (
                      <a
                        className="pill-filter active"
                        href={firstHref}
                        data-launch-pathway={thm.theme_id}
                        dir={dir}
                        onClick={() => {
                          try {
                            sessionStorage.setItem("sm_active_theme_pathway", thm.theme_id);
                          } catch {
                            // ignore private-mode storage errors
                          }
                        }}
                      >
                        {dict.themeStartPathwayBtn}
                      </a>
                    )}
                  </div>
                  <div className="pathway-steps">
                    {thm.study_pathway.map((st) => {
                      const te = tocById[st.maamar_id];
                      const roleLabel =
                        uiLang === "en"
                          ? PATHWAY_ROLE_LABELS_EN[st.pathway_role] ??
                            st.pathway_role_label_he
                          : st.pathway_role_label_he;
                      const secLbl = sectionTitleUi(
                        uiLang,
                        te?.section_id ?? "",
                        te?.section_title_he ?? st.section_title_he,
                      );
                      const yrLbl = yearDisplayUi(
                        uiLang,
                        te?.year_he ?? st.year_he,
                        te?.year_numeric,
                      );
                      const href =
                        actions.buildMaamarUrl?.(st.maamar_id) ??
                        `/maamar/${st.maamar_id}`;
                      return (
                        <a
                          key={`${thm.theme_id}-step-${String(st.step)}-${st.maamar_id}`}
                          className="pathway-step"
                          href={href}
                          data-pathway-theme={thm.theme_id}
                          onClick={() => {
                            try {
                              sessionStorage.setItem("sm_active_theme_pathway", thm.theme_id);
                            } catch {
                              // ignore private-mode storage errors
                            }
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              gap: "0.45rem",
                              flexWrap: "wrap",
                              marginBottom: "0.2rem",
                            }}
                          >
                            <span className="card-inline-label" dir={dir}>
                              {dict.themeStepLabel(
                                st.step,
                                intToGematria(st.step),
                                roleLabel,
                              )}
                            </span>
                            <span className="occ-chip" dir={dir}>
                              {secLbl} · {yrLbl}
                            </span>
                          </div>
                          <div dir="rtl" style={{ fontWeight: 700 }}>
                            {te?.header_he ?? st.maamar_id}
                          </div>
                          <div className="text-muted-sm" dir="rtl">
                            {st.distinctive_angle_he}
                          </div>
                        </a>
                      );
                    })}
                  </div>
                </div>
                );
              })()}
            </section>
          );
        })
        )}
      </div>
    </>
  );
});
