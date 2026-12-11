/**
 * Complete Hebrew / English UI dictionaries and taxonomy/label formatters
 * for the Shem MiShmuel React UI.
 */

import {
  formatOccasionLabel,
  formatRefUi,
  intToGematria,
} from "../../ui-helpers.js";
import type { UiLang } from "../types/corpus.ts";

export interface MotifRelationLabels {
  readonly originator: string;
  readonly independent: string;
  readonly echoes_earlier: string;
  readonly same_lineage: string;
}

export interface UiStrings {
  readonly pageTitle: string;
  readonly brandEmblem: string;
  readonly brandMain: string;
  readonly brandSub: string;
  readonly brandHomeTitle: string;
  readonly mainNavAria: string;
  readonly tabReader: string;
  readonly tabReaderShort: string;
  readonly tabTopics: string;
  readonly tabTopicsShort: string;
  readonly tabSources: string;
  readonly tabSourcesShort: string;
  readonly tabThemes: string;
  readonly tabThemesShort: string;
  readonly auditBtnTitle: string;
  readonly trustDefault: string;
  readonly trustSummary: (m: number, links: number) => string;
  readonly langSwitchTitle: string;
  readonly nikudBtn: string;
  readonly nikudBtnTitle: string;
  readonly punctBtn: string;
  readonly punctBtnTitle: string;
  readonly subSegBadge: (segG: string, subIdx: number, segN?: number) => string;
  readonly fontSizeAria: string;
  readonly fontDec: string;
  readonly fontInc: string;
  readonly fontDecTitle: string;
  readonly fontIncTitle: string;
  readonly themeBtnTitle: string;
  readonly themeLightShort: string;
  readonly themeDarkShort: string;
  readonly miniOutlineAria: string;
  readonly selectionToolbarAria: string;
  readonly mobileTocTitle: string;
  readonly mobileTocShort: string;
  readonly mobileDisplayShort: string;
  readonly mobileDisplayTitle: string;

  readonly tocSearchPlaceholder: string;
  readonly tocAxisAria: string;
  readonly axisParsha: string;
  readonly axisYear: string;
  readonly axisOccasions: string;
  readonly axisHeaders: string;
  readonly tocAllHeaders: string;
  readonly tocCountMaamarim: (n: number) => string;
  readonly tocYearPrefix: (yrHe: string) => string;
  readonly tocItemMeta: (mins: number, cits: number) => string;
  readonly tocDhPrefix: string;
  readonly tocNoMatches: string;
  readonly tocFutureParshiyos: string;

  readonly studyModeAria: string;
  readonly modeElucidated: string;
  readonly modeElucidatedTitle: string;
  readonly modePure: string;
  readonly modePureTitle: string;
  readonly modeKinyan: string;
  readonly modeKinyanTitle: string;
  readonly printBtn: string;
  readonly printBtnTitle: string;
  readonly loadingCorpus: string;
  readonly loadingMaamarPrefix: string;
  readonly loadError: (msg: string) => string;

  readonly folioCenterTitle: string;
  readonly folioSecYear: (secHe: string, yrHe: string, secEn?: string, yrNum?: number | null) => string;
  readonly chapterSiblingBadge: (idx: number, total: number) => string;
  readonly mavoTitle: string;
  readonly mavoOpeningAnchor: (refUi: string) => string;
  readonly kinyanVeilLead: string;
  readonly kinyanVeilBody: string;
  readonly kinyanRevealMavo: string;
  readonly kushyaCardTitle: string;
  readonly kushyaJumpHint: (fromG: string, toG: string, fromN?: number, toNums?: string) => string;
  readonly coreYesodLabel: string;
  readonly halachaBridgeLabel: string;
  readonly avodahTakeawayLabel: string;
  readonly openSegBiur: string;
  readonly kinyanSegPromptPrefix: string;
  readonly revealSegBiur: string;
  readonly glossesStripLabel: string;
  readonly popoverAbbrTag: string;
  readonly popoverTypoTag: string;
  readonly ayenOdLabel: string;
  readonly iyunFilterAll: string;
  readonly iyunCourtAll: string;
  readonly oralTraditionBadge: string;
  readonly sefariaSegLink: string;
  readonly sefariaSegTitle: string;
  readonly segPermalinkTitle: (segG: string, segN?: number) => string;
  readonly subSegPermalinkTitle: (segG: string, subIdx: number, segN?: number) => string;

  readonly hearotHeading: string;
  readonly badgeUnconfirmed: string;
  readonly badgeUnconfirmedTitle: string;
  readonly badgeVerifiedTitle: string;
  readonly hearaUnavailableHint: string;
  readonly girsaNotePrefix: string;
  readonly identifiedSourcePrefix: string;

  readonly iyunimHeading: string;
  readonly guidingQuestionPrefix: string;
  readonly oneLineNotePrefix: string;
  readonly drawerParTitle: (seferUi: string) => string;
  readonly openSeferInSefaria: (seferUi: string) => string;
  readonly openExternalSource: string;
  readonly openInternalMaamar: string;
  readonly blindReportBtn: (tot: number) => string;
  readonly relatedThemesHeading: string;
  readonly prevMaamarPrefix: string;
  readonly nextMaamarPrefix: string;

  readonly drawerAria: string;
  readonly closeAria: string;
  readonly drawerCitTitle: (refUi: string) => string;
  readonly drawerUnavailTitle: (refUi: string) => string;
  readonly unavailStepLabel: string;
  readonly unavailBannerHeading: string;
  readonly unavailFallbackDetail: string;
  readonly unavailContextLabel: (segN: number) => string;
  readonly unavailMetaHeading: string;
  readonly unavailMetaWork: string;
  readonly unavailMetaLocus: string;
  readonly unavailMetaAuthor: string;
  readonly unavailMetaCategory: string;
  readonly unavailMetaMode: string;
  readonly unavailMetaRole: string;
  readonly unavailMetaRequestedRefs: string;
  readonly unavailMetaCatalogId: string;
  readonly unavailBiurLabel: string;
  readonly unavailNotesLabel: string;
  readonly unavailProvidersLabel: string;
  readonly unavailLeadsToggle: (n: number) => string;
  readonly unavailLeadsDisclaimer: string;
  readonly unavailSearchLabel: string;
  readonly unavailOtherAppearances: (n: number) => string;
  readonly methodDeterministic: string;
  readonly methodBlindAgent: string;
  readonly quoteInSmLabel: (segG: string, segN?: number) => string;
  readonly girsaBannerPrefix: string;
  readonly openFullChapterSefaria: string;
  readonly openSourceOnProvider: (prov: string) => string;
  readonly openInProvider: (prov: string) => string;
  readonly otherAppearancesLabel: (n: number) => string;
  readonly auditReceiptHeader: (aid: string) => string;
  readonly auditDetChecks: (pct: number) => string;
  readonly auditDetChecksExternal: (prov: string, pct: number) => string;
  readonly auditDetChecksUnavailable: string;
  readonly auditIndepSummary: string;
  readonly sourceLicensePrefix: string;
  readonly editionPrefix: string;
  readonly licensePrefix: string;
  readonly modalSourceLicensesHeading: string;
  readonly modalSourceItemsCount: (n: number) => string;
  readonly selfRefDrawerTitle: (refUi: string) => string;
  readonly selfRefTargetLabel: string;
  readonly selfRefAnchorExcerptLabel: (segG: string, segN?: number) => string;
  readonly selfRefSummaryLabel: string;
  readonly selfRefTargetParagraphStepLabel: (segG: string, segN?: number) => string;
  readonly selfRefOpenHere: string;
  readonly selfRefOpenParagraph: (segG: string, segN?: number) => string;
  readonly selfRefOpenSefaria: string;
  readonly selfRefSameMaamarLabel: string;
  readonly selfRefSharedSourcesLabel: string;

  readonly drawerAuditTitle: string;
  readonly auditVerifiedFallback: (aid: string) => string;
  readonly auditIdLabel: string;
  readonly auditIsolationTitle: string;
  readonly auditIsolationBody: string;
  readonly auditBlindSourceClaim: string;
  readonly auditBlindTargetClaim: string;
  readonly auditScoreTitle: (tot: number) => string;
  readonly auditScoreBreakdown: (sa: number, cd: number, pv: number) => string;

  readonly topicsHeroTitle: string;
  readonly topicsHeroSub: string;
  readonly subtabConcepts: string;
  readonly subtabQuestions: string;
  readonly subtabBridges: string;
  readonly subtabMeshalim: string;
  readonly subtabLineage: string;
  readonly subtabMotifs: string;
  readonly collectiveMotifsHeading: string;
  readonly additionalWitnessesLabel: (n: number) => string;
  readonly motifCrossYearsLabel: (n: number) => string;
  readonly collectiveBadgeLabel: (n: number) => string;
  readonly witnessCountChip: (n: number) => string;
  readonly showExcerptLabel: string;
  readonly noMotifsFound: string;
  readonly motifRelations: MotifRelationLabels;
  readonly topicSearchPlaceholder: string;
  readonly noTopicsFound: string;
  readonly loadingQuestions: string;
  readonly kindDiscourseKushya: string;
  readonly kindParallelIyun: (seferUi: string) => string;
  readonly fromMaamarPrefix: string;
  readonly loadingBridges: string;
  readonly bridgeMaamarPrefix: string;
  readonly citedViaLabel: string;
  readonly chainChildrenLabel: string;
  readonly unavailableIntermediaryHint: string;
  readonly verbalDiyukBadge: (phrase: string) => string;
  readonly explicitSelfRefBadge: string;
  readonly sharedAnchorsPrefix: string;
  readonly lineageTriadHeading: string;
  readonly triadRootLabel: string;
  readonly triadAvneiNezerLabel: string;
  readonly triadTargetLabel: string;
  readonly kushyaMatrixHeading: string;
  readonly kushyaSingleHeading: string;
  readonly halachaBridgeGraphHeading: string;
  readonly rarePairBridgeHeading: string;
  readonly mashalIndexHeading: string;
  readonly noGraphDataHint: string;

  readonly sourcesHeroTitle: string;
  readonly sourcesHeroSub: string;
  readonly sourceSearchPlaceholder: string;
  readonly allSourcesPill: string;
  readonly openInSefaria: string;
  readonly noSourcesFound: string;

  readonly themesHeroTitle: string;
  readonly themesHeroSub: string;
  readonly themeBadgeCount: (n: number) => string;
  readonly themeCoherenceBadge: (pct: number) => string;
  readonly themeCoreQuestion: string;
  readonly themeChronoEvolution: string;
  readonly themePathwayHeading: string;
  readonly themeStepLabel: (stepNum: number, stepG: string, roleLbl: string) => string;

  readonly modalHeading: string;
  readonly modalSourceLicense: string;
  readonly modalPrimarySourceVal: string;
  readonly modalNikudEngine: string;
  readonly modalNikudVal: string;
  readonly statTotalMaamarim: string;
  readonly statTotalSegments: string;
  readonly statLocalDbSegs: string;
  readonly statDetCitations: string;
  readonly statBlindCitations: string;
  readonly statUnavailableCitations: string;
  readonly statBlindParallels: string;
  readonly statRejectedParallels: string;
  readonly statVerifiedThemes: string;

  readonly searchBtnShort: string;
  readonly searchBtnTitle: string;
  readonly studyHubBtnShort: string;
  readonly studyHubBtnTitle: string;
  readonly displayPrefsTitle: string;
  readonly focusBtn: string;
  readonly focusBtnTitle: string;
  readonly shortcutsBtnTitle: string;
  readonly prevCitTitle: string;
  readonly nextCitTitle: string;
  readonly dockDrawerTitle: string;
  readonly themeSepiaShort: string;
  readonly markLearned: string;
  readonly learnedBadge: string;
  readonly returnToLabel: string;
  readonly continueReadingLabel: string;
  readonly kinyanRevealAll: string;
  readonly kinyanResetAll: string;
  readonly kinyanPinnedPrefix: string;
  readonly copyWithCitBtn: string;
  readonly highlightBtn: string;
  readonly personalNoteBtn: string;
  readonly bookmarkBtn: string;
  readonly copiedToast: string;
  readonly highlightAddedToast: string;
  readonly noteSavedToast: string;
  readonly bookmarkAddedToast: string;
  readonly bookmarkRemovedToast: string;
  readonly personalNoteTitle: string;
  readonly personalNotePlaceholder: string;
  readonly saveBtn: string;
  readonly deleteBtn: string;
  readonly cancelBtn: string;
  readonly searchModalTitle: string;
  readonly searchModalPlaceholder: string;
  readonly searchLoadingCorpus: (done: number, total: number) => string;
  readonly searchNoResults: string;
  readonly searchResultCount: (n: number) => string;
  readonly printModalTitle: string;
  readonly printOptMavo: string;
  readonly printOptGlosses: string;
  readonly printOptHearot: string;
  readonly printOptIyunim: string;
  readonly printOptNotes: string;
  readonly printOptTwoCol: string;
  readonly printDoBtn: string;
  readonly studyHubTitle: string;
  readonly studyTabBookmarks: string;
  readonly studyTabNotes: string;
  readonly studyTabLearned: string;
  readonly studyTabBackup: string;
  readonly exportJsonBtn: string;
  readonly importJsonBtn: string;
  readonly cacheOfflineBtn: string;
  readonly cacheOfflineProgress: (d: number, t: number) => string;
  readonly cacheOfflineDone: string;
  readonly shortcutsModalTitle: string;
  readonly prefsThemeLabel: string;
  readonly prefsThemeLight: string;
  readonly prefsThemeSepia: string;
  readonly prefsThemeDark: string;
  readonly prefsFontLabel: string;
  readonly prefsDensityLabel: string;
  readonly prefsDensityCompact: string;
  readonly prefsDensityStandard: string;
  readonly prefsDensitySpacious: string;
  readonly prefsInlineRt: string;
  readonly prefsInlineTypos: string;
  readonly prefsQuietMarkup: string;
  readonly mistakesBtnShort: string;
  readonly mistakesBtnTitle: string;
  readonly mistakesModalTitle: string;
  readonly mistakesTabReport: string;
  readonly mistakesTabEdit: string;
  readonly mistakesTabQueue: string;
  readonly reportMistakeSegBtn: string;
  readonly reportMistakeSelBtn: string;
  readonly reportMistakeItemBtn: string;
  readonly mistakeLocationLabel: string;
  readonly mistakeCategoryLabel: string;
  readonly mistakeSelectedTextLabel: string;
  readonly mistakeSelectedTextPlaceholder: string;
  readonly mistakeContextLabel: string;
  readonly mistakeContextPlaceholder: string;
  readonly mistakeSubmitBtn: string;
  readonly mistakeUpdateBtn: string;
  readonly mistakeCopyPromptBtn: (n: number) => string;
  readonly mistakeCopyJsonBtn: string;
  readonly mistakeExportJsonBtn: string;
  readonly mistakeImportJsonBtn: string;
  readonly mistakeClearAllBtn: string;
  readonly mistakeClearConfirmPrompt: (n: number) => string;
  readonly mistakeClearConfirmBtn: string;
  readonly mistakeFilterAll: string;
  readonly mistakeEditBtn: string;
  readonly mistakeEmptyState: string;
  readonly mistakeSavedToast: (n: number) => string;
  readonly mistakeUpdatedToast: string;
  readonly mistakeDeletedToast: string;
  readonly mistakeClearedToast: string;
  readonly mistakeCopiedPromptToast: (n: number) => string;
  readonly mistakeCopiedJsonToast: string;
  readonly mistakeImportedToast: (n: number) => string;
  readonly mistakeCopyErrorToast: string;
}

export const UI_STRINGS: Readonly<Record<UiLang, UiStrings>> = {
  he: {
    pageTitle: "שם משמואל — מהדורת עיון אינטראקטיבית | וישב וחנוכה",
    brandEmblem: "ש״מ",
    brandMain: "שם משמואל",
    brandSub: "רבי שמואל בורנשטיין מסוכטשוב · מהדורת עיון מנוקדת ומקושרת",
    brandHomeTitle: "חזרה לתחילת הספר",
    mainNavAria: "ניווט ראשי",
    tabReader: "עיון בספר",
    tabReaderShort: "עיון",
    tabTopics: "מפתח נושאים וקושיות",
    tabTopicsShort: "נושאים",
    tabSources: "מפתח מראי מקומות",
    tabSourcesShort: "מקורות",
    tabThemes: "חבורות ונושאים משותפים",
    tabThemesShort: "חבורות",
    auditBtnTitle: "צפה בדו״ח האימות העיוור ומקורות המהדורה",
    trustDefault: "אימות עיוור פעיל",
    trustSummary: (m, links) => `${String(m)} מאמרים · ${String(links)} קישורים מאומתים`,
    langSwitchTitle: "שפת תוויות הממשק: עברית / English (L)",
    nikudBtn: "ניקוד",
    nikudBtnTitle: "הצג / הסתר ניקוד במקור (N)",
    punctBtn: "פיסוק",
    punctBtnTitle: "הצג / הסתר פיסוק מודרני וחלוקת פסקאות (P)",
    subSegBadge: (segG, subIdx) => `אות ${segG} · ${String(subIdx)}`,
    fontSizeAria: "גודל גופן",
    fontDec: "א−",
    fontInc: "א+",
    fontDecTitle: "הקטן גופן",
    fontIncTitle: "הגדל גופן",
    themeBtnTitle: "מצב בהיר / ספיה / כהה (T)",
    themeLightShort: "מצב בהיר",
    themeDarkShort: "מצב כהה",
    miniOutlineAria: "ניווט במאמר",
    selectionToolbarAria: "פעולות טקסט נבחר",
    mobileTocTitle: "תוכן העניינים",
    mobileTocShort: "תוכן",
    mobileDisplayShort: "תצוגה",
    mobileDisplayTitle: "אפשרויות תצוגה, שפה ואימות",

    tocSearchPlaceholder: "חיפוש בכותרת, ד״ה, שנה או נושא... (/)",
    tocAxisAria: "סידור תוכן העניינים",
    axisParsha: "פרשה ומועד",
    axisYear: "לפי שנים",
    axisOccasions: "זמנים וד׳ פרשיות",
    axisHeaders: "כותרות",
    tocAllHeaders: "כל כותרות המאמרים",
    tocCountMaamarim: (n) => `${String(n)} מאמרים`,
    tocYearPrefix: (yrHe) => `שנת ${yrHe}`,
    tocItemMeta: (mins, cits) => `${String(mins)} דק׳ · ${String(cits)} מקורות`,
    tocDhPrefix: "ד״ה:",
    tocNoMatches: "לא נמצאו מאמרים התואמים לחיפוש.",
    tocFutureParshiyos: "מוכן לקליטת מאמרי פרשיות אלו בהרחבת המאגר",

    studyModeAria: "מצב לימוד",
    modeElucidated: "מהדורת עיון",
    modeElucidatedTitle: "מקור מנוקד עם כותרות צד לכל פסקה וביאור מונחים נקודתי",
    modePure: "מקור בלבד",
    modePureTitle: "צורת הדף הנקייה עם פתיחת ראשי תיבות וביאור מונחים במעבר עכבר",
    modeKinyan: "מצב קנין (יגיעה)",
    modeKinyanTitle: "מצב בית מדרש ליגיעה עצמית: חשיפה הדרגתית של הקושיות, היסוד והערות הצד",
    printBtn: "🖨 הדפס דף לימוד",
    printBtnTitle: "הדפס מאמר זה עם מקורותיו כדף חבורה",
    loadingCorpus: "טוען את מאגר שם משמואל...",
    loadingMaamarPrefix: "פותח מאמר:",
    loadError: (msg) => `שגיאה בטעינת הנתונים: ${msg}`,

    folioCenterTitle: "שם משמואל",
    folioSecYear: (secHe, yrHe) => `${secHe} · שנת ${yrHe}`,
    chapterSiblingBadge: (idx, total) =>
      `מאמר ${intToGematria(idx)} מתוך ${intToGematria(total)} בפרק`,
    mavoTitle: "מבוא למאמר ומפת המהלך",
    mavoOpeningAnchor: (refUi) => `מקור הפתיחה: ${refUi} ↗`,
    kinyanVeilLead: "מצב קנין פעיל:",
    kinyanVeilBody:
      "קרא תחילה את לשון ה׳שם משמואל׳ בפנים ועיין במקורות, ונסה לעמוד בעצמך על הקושיות והיסוד.",
    kinyanRevealMavo: "גלה את מפת הקושיות והיסוד",
    kushyaCardTitle: "לחץ להדגשת מקום הקושיא והתירוץ בגוף המאמר",
    kushyaJumpHint: (fromG, toG) => `אות ${fromG} ← ${toG}`,
    coreYesodLabel: "היסוד המרכזי:",
    halachaBridgeLabel: "גשר הלכה–חסידות:",
    avodahTakeawayLabel: "נקודה לעבודת ה׳:",
    openSegBiur: "הצג כותרת צד וביאור מונחים",
    kinyanSegPromptPrefix: "שאלת התבוננות ליגיעה עצמית:",
    revealSegBiur: "חשוף הדרכת הצד",
    glossesStripLabel: "ביאור מונחים:",
    popoverAbbrTag: "ר״ת:",
    popoverTypoTag: "טעות דפוס · צ״ל:",
    ayenOdLabel: "עיין עוד:",
    iyunFilterAll: "הכל",
    iyunCourtAll: "כל החצרות",
    oralTraditionBadge: "מסורת בע״פ",
    sefariaSegLink: "ספריא ↗",
    sefariaSegTitle: "פתח קטע זה בספריא",
    segPermalinkTitle: (segG) => `קישור ישיר לקטע ${segG}`,
    subSegPermalinkTitle: (segG, subIdx) => `קישור ישיר לקטע ${segG} · ${String(subIdx)}`,

    hearotHeading: "הערות ומראי מקומות",
    badgeUnconfirmed: "○ טקסט אינו זמין",
    badgeUnconfirmedTitle: "טקסט המקור המלא אינו זמין כעת בספריא או במאגרים העבריים הפתוחים",
    badgeVerifiedTitle: "מאומת מול לשון המקור",
    hearaUnavailableHint:
      "טקסט המקור המלא אינו זמין כעת במאגר — לחצו להקשר מלא, פרטי חיפוש ולינקים לבדיקה ידנית",
    girsaNotePrefix: "הערת נוסח:",
    identifiedSourcePrefix: "זיהוי המקור:",

    iyunimHeading: "עיונים והשוואות בספרי החסידות, המפרשים והלמדנות",
    guidingQuestionPrefix: "שאלת העיון:",
    oneLineNotePrefix: "תמצית ההקבלה:",
    drawerParTitle: (seferUi) => `עיין עוד והשוואה: ${seferUi}`,
    openSeferInSefaria: (seferUi) => `פתח את ה׳${seferUi}׳ בספריא ↗`,
    openExternalSource: "פתח במקור ↗",
    openInternalMaamar: "פתח מאמר זה בשם משמואל ←",
    blindReportBtn: (tot) => `✓ דו״ח משגיח עיוור (${String(tot)}/10)`,
    relatedThemesHeading: "חבורות ונושאים משותפים בספר",
    prevMaamarPrefix: "→ המאמר הקודם:",
    nextMaamarPrefix: "המאמר הבא:",

    drawerAria: "עיין בפנים ופרטי אימות",
    closeAria: "סגור",
    drawerCitTitle: (refUi) => `עיין בפנים: ${refUi}`,
    drawerUnavailTitle: (refUi) => `מקור חסר טקסט מלא: ${refUi}`,
    unavailStepLabel: "תמצית הפסקה ב׳שם משמואל׳:",
    unavailBannerHeading: "טקסט המקור המלא אינו זמין כעת",
    unavailFallbackDetail:
      "המקור מובא בגוף מאמר 'שם משמואל', אך טקסט המקור המלא טרם נמצא במאגר ספריא המקומי או במאגרים העבריים הפתוחים המחוברים.",
    unavailContextLabel: (segN) => `ההקשר בשם משמואל (פסקה ${String(segN)}):`,
    unavailMetaHeading: "פרטי זיהוי וקיטלוג של המקור החסר",
    unavailMetaWork: "החיבור המצוין:",
    unavailMetaLocus: "מראה מקום משוער:",
    unavailMetaAuthor: "מחבר / מסורת:",
    unavailMetaCategory: "קטגוריה:",
    unavailMetaMode: "אופן ההבאה:",
    unavailMetaRole: "תפקיד במאמר:",
    unavailMetaRequestedRefs: "מפתחות חיפוש:",
    unavailMetaCatalogId: "מזהה לתיקון (Catalog ID):",
    unavailBiurLabel: "ביאור הסוגיה בהקשר זה:",
    unavailNotesLabel: "הערות מחקר ונוסח:",
    unavailProvidersLabel: "מאגרים שנבדקו אוטומטית:",
    unavailLeadsToggle: (n) => `מועמדים חלקיים לבדיקה ידנית (${String(n)} הצעות לא מאומתות)`,
    unavailLeadsDisclaimer:
      "אלו תוצאות קרובות שלא עברו את סף ההתאמה הדטרמיניסטי — יש לאמת ידנית לפני אימוץ.",
    unavailSearchLabel: "קישורי חיפוש ישירים לאיתור המקור:",
    unavailOtherAppearances: (n) => `מאמרים נוספים במהדורה זו המביאים מקור זה (${String(n)}):`,
    methodDeterministic: "התאמה מדויקת אוטומטית",
    methodBlindAgent: "אומת ע״י סוכן עיוור",
    quoteInSmLabel: (segG) => `לשון הציטוט בשם משמואל (אות ${segG}):`,
    girsaBannerPrefix: "הערת נוסח ודיוק:",
    openFullChapterSefaria: "פתח את הפרק המלא בספריא ↗",
    openSourceOnProvider: (prov) => `פתח את המקור ב-${prov} ↗`,
    openInProvider: (prov) => `פתח ב-${prov} ↗`,
    otherAppearancesLabel: (n) => `מאמרים נוספים במהדורה זו המביאים מקור זה (${String(n)}):`,
    auditReceiptHeader: (aid) => `קבלה מאת סוכן האימות חסר-ההקשר (${aid}):`,
    auditDetChecks: (pct) => `בדיקת קיום במאגר ספריא מקומי: ✓ | חפיפת תווים: ${String(pct)}%`,
    auditDetChecksExternal: (prov, pct) =>
      `בדיקת אימות מול מאגר ${prov}: ✓ | חפיפת תווים: ${String(pct)}%`,
    auditDetChecksUnavailable:
      "בדיקת טקסט מלא במאגרים המחוברים: ✗ (טקסט המקור אינו זמין כעת)",
    auditIndepSummary: "סיכום בלתי-תלוי:",
    sourceLicensePrefix: "מקור ורישיון:",
    editionPrefix: "מהדורה:",
    licensePrefix: "רישיון:",
    modalSourceLicensesHeading: "רישיונות וזכויות מאגרי המקורות:",
    modalSourceItemsCount: (n) => `${n.toLocaleString()} מובאות`,
    selfRefDrawerTitle: (refUi) => `הפניה עצמית בספר: ${refUi}`,
    selfRefTargetLabel: "מובא קודם לכן בספר:",
    selfRefAnchorExcerptLabel: (segG) => `לשון ההפניה בשם משמואל (אות ${segG}):`,
    selfRefSummaryLabel: "סיכום המאמר שאליו מופנה הקישור:",
    selfRefTargetParagraphStepLabel: (segG) => `תוכן הפסקה הרלוונטית (אות ${segG}):`,
    selfRefOpenHere: "פתח מאמר זה בשם משמואל ←",
    selfRefOpenParagraph: (segG) => `עבור לפסקה הרלוונטית במאמר (אות ${segG}) ←`,
    selfRefOpenSefaria: "פתח את המאמר המוקדם בספריא ↗",
    selfRefSameMaamarLabel: "הפניה לפסקה קודמת במאמר זה:",
    selfRefSharedSourcesLabel: "מקורות משותפים בין המאמרים:",

    drawerAuditTitle: "דו״ח אימות עיוור (Context-Free Mashgiach)",
    auditVerifiedFallback: (aid) => `פרטי הביקורת (${aid}) אומתו בהצלחה.`,
    auditIdLabel: "מזהה ביקורת:",
    auditIsolationTitle: "הפרדת הקשר מוחלטת:",
    auditIsolationBody:
      "סוכן האימות קיבל אך ורק את לשון ה׳שם משמואל׳ ואת הלשון המדויקת מספריא, ללא כותרת המאמר וללא טיוטת ההערה של העורך.",
    auditBlindSourceClaim: "חילוץ עיוור של סברת ה׳שם משמואל׳:",
    auditBlindTargetClaim: "חילוץ עיוור של סברת מקור ההשוואה:",
    auditScoreTitle: (tot) => `ניקוד המשגיח העיוור: ${String(tot)}/10`,
    auditScoreBreakdown: (sa, cd, pv) =>
      `ציר פסוק/מדרש משותף: ${String(sa)}/2 · עומק סברתי: ${String(cd)}/5 · תרומה לימודית: ${String(pv)}/3`,

    topicsHeroTitle: "מפתח נושאים, מושגי החסידות ומפתח הקושיות",
    topicsHeroSub:
      "מיפוי שיטתי של יסודות המחשבה, לקסיקון מושגי סוכטשוב–קוצק–מהר״ל, ואינדקס השאלות והעיונים בפרשת וישב ובחנוכה",
    subtabConcepts: "מושגים ונושאים",
    subtabQuestions: "מפתח הקושיות והעיונים",
    subtabBridges: "גשר הלכה–חסידות (בית אבא)",
    subtabMeshalim: "מפתח המשלים",
    subtabLineage: "שלשלת המסירה",
    subtabMotifs: "קושיות ומקורות שבספרים",
    collectiveMotifsHeading: "מקורות קבוצתיים שבספרים ובמפרשים לאורך השנים",
    additionalWitnessesLabel: (n) => `מקורות נוספים בספרים (${String(n)})`,
    motifCrossYearsLabel: (n) => `מופיע גם בשם משמואל (${String(n)})`,
    collectiveBadgeLabel: (n) => `בספרים · ${String(n)} מקורות`,
    witnessCountChip: (n) => `${String(n)} מקורות`,
    showExcerptLabel: "הצג לשון המקור",
    noMotifsFound: "לא נמצאו מקורות קבוצתיים תואמים.",
    motifRelations: {
      originator: "מקור ראשון",
      independent: "עד נוסף",
      echoes_earlier: "מביא קודמו",
      same_lineage: "בית מדרש סמוך",
    },
    topicSearchPlaceholder: "סנן מושגים, הגדרות או קושיות...",
    noTopicsFound: "לא נמצאו מושגים מתאימים.",
    loadingQuestions: "אוסף את כל הקושיות ושאלות העיון מכל המאמרים...",
    kindDiscourseKushya: "קושיא בגוף המאמר",
    kindParallelIyun: (seferUi) => `עיון והשוואה (${seferUi})`,
    fromMaamarPrefix: "מתוך:",
    loadingBridges: "טוען גשרי הלכה–חסידות...",
    bridgeMaamarPrefix: "מאמר:",
    citedViaLabel: "מובא דרך:",
    chainChildrenLabel: "מקורות פנימיים בקישור זה:",
    unavailableIntermediaryHint: "טקסט מקור ביניים זה אינו זמין",
    verbalDiyukBadge: (phrase) => (phrase ? `דיוק מילולי: ”${phrase}“` : "דיוק מילולי"),
    explicitSelfRefBadge: "מראה מקום מפורש של המחבר",
    sharedAnchorsPrefix: "מקורות ציר משותפים:",
    lineageTriadHeading: "שלשלת המסירה (שורש ← אבני נזר ← שם משמואל)",
    triadRootLabel: "מקור השורש",
    triadAvneiNezerLabel: "בית אבא (אבני נזר)",
    triadTargetLabel: "שם משמואל",
    kushyaMatrixHeading: "מטריצת קושיות חוזרות לאורך השנים",
    kushyaSingleHeading: "קושיות ושאלות עיון במאמרים",
    halachaBridgeGraphHeading: "מפת גשרי הלכה ואגדה מקובצים",
    rarePairBridgeHeading: "גשרי זוגות מקורות נדירים",
    mashalIndexHeading: "מפתח משלים ודוגמאות לאורך המאמרים",
    noGraphDataHint: "נתוני הגרף נטענים או שטרם נבנה graph.json.",

    sourcesHeroTitle: "מפתח מראי מקומות",
    sourcesHeroSub:
      "ערוך כסדר הקודש: תנ״ך, ש״ס בבלי, מדרשי חז״ל, זוהר וקבלה, מהר״ל וספרי החסידות — עם קישור ישיר לספריא ולכל מאמר המבאר את המקור",
    sourceSearchPlaceholder: "חפש פסוק, מסכת, דף, מדרש או ספר חסידות...",
    allSourcesPill: "כל המקורות",
    openInSefaria: "פתח בספריא ↗",
    noSourcesFound: "לא נמצאו מראי מקומות תואמים.",

    themesHeroTitle: "חבורות ונושאים משותפים בספר",
    themesHeroSub:
      "קבוצות מאמרים מפרשת וישב ומחנוכה הסובבים על ציר רעיוני אחד, מסודרים כמסלול לימוד מדורג מהנחת היסוד ועד ההתפתחות לאורך השנים",
    themeBadgeCount: (n) => `חבורה נושאית · ${String(n)} מאמרים`,
    themeCoherenceBadge: (pct) => `✓ לכידות מאומתת (${String(pct)}%)`,
    themeCoreQuestion: "שאלת היסוד המשותפת:",
    themeChronoEvolution: "התפתחות לאורך השנים:",
    themePathwayHeading: "מסלול לימוד מומלץ בחבורה:",
    themeStepLabel: (_stepNum, stepG, roleLbl) => `שלב ${stepG} · ${roleLbl}`,

    modalHeading: "על המהדורה ומנגנון האימות העיוור",
    modalSourceLicense: "מקור הטקסט והרישיון:",
    modalPrimarySourceVal:
      "ספר שם משמואל, דפוס ראשון פיוטרקוב תרפ״ז–תרצ״ד (דרך ספריית ספריא — נחלת הכלל)",
    modalNikudEngine: "מנוע ניקוד:",
    modalNikudVal: "נקדן דיקטה רבני + שער שמירת אותיות קשיח (0 שינויי כתיב)",
    statTotalMaamarim: "סה״כ מאמרים במהדורה:",
    statTotalSegments: "סה״כ קטעי מקור וביאור:",
    statLocalDbSegs: "קטעי ספריא במאגר החיפוש המקומי:",
    statDetCitations: "מראי מקומות מאומתים דטרמיניסטית:",
    statBlindCitations: "מראי מקומות מאומתים ע״י סוכן עיוור:",
    statUnavailableCitations: "מקורות שטקסטם המלא חסר כעת (בקטלוג התיקון):",
    statBlindParallels: "השוואות חסידות שאושרו עיוורת:",
    statRejectedParallels: "השוואות שטחיות/מסיחים שנפסלו:",
    statVerifiedThemes: "חבורות נושאיות מאומתות:",

    searchBtnShort: "חיפוש",
    searchBtnTitle: "חיפוש מלא בספר (Ctrl+K)",
    studyHubBtnShort: "הלימוד שלי",
    studyHubBtnTitle: "סימניות, הערות אישיות ומעקב לימוד",
    displayPrefsTitle: "הגדרות תצוגה, גופן, ר״ת ושוליים",
    focusBtn: "⤢ מיקוד",
    focusBtnTitle: "מצב מיקוד: הסתר תוכן עניינים (F)",
    shortcutsBtnTitle: "קיצורי מקלדת (?)",
    prevCitTitle: "מראה מקום קודם ([)",
    nextCitTitle: "מראה מקום הבא (])",
    dockDrawerTitle: "הצמד חלונית לצד הדף",
    themeSepiaShort: "ספיה",
    markLearned: "סמן כנלמד",
    learnedBadge: "✓ נלמד",
    returnToLabel: "↩ חזרה אל:",
    continueReadingLabel: "המשך לימוד:",
    kinyanRevealAll: "חשוף הכל",
    kinyanResetAll: "אפס",
    kinyanPinnedPrefix: "קושיה מרכזית:",
    copyWithCitBtn: "📋 העתק עם מקור",
    highlightBtn: "🖍 הדגש",
    personalNoteBtn: "📝 הערה",
    bookmarkBtn: "🔖 סימניה",
    copiedToast: "הועתק ללוח עם מראה מקום",
    highlightAddedToast: "ההדגשה נשמרה",
    noteSavedToast: "ההערה נשמרה",
    bookmarkAddedToast: "הסימניה נוספה",
    bookmarkRemovedToast: "הסימניה הוסרה",
    personalNoteTitle: "הערה אישית לקטע",
    personalNotePlaceholder: "כתוב כאן חידוש, הערה או שאלה אישית לקטע זה...",
    saveBtn: "שמור",
    deleteBtn: "מחק",
    cancelBtn: "ביטול",
    searchModalTitle: "חיפוש מלא בגוף הספר",
    searchModalPlaceholder: "הקלד מילה או ביטוי (ללא צורך בניקוד)...",
    searchLoadingCorpus: (done, total) => `טוען מאמרים לחיפוש (${String(done)}/${String(total)})...`,
    searchNoResults: "לא נמצאו תוצאות מתאימות.",
    searchResultCount: (n) => `נמצאו ${String(n)} תוצאות`,
    printModalTitle: "אפשרויות הדפסת דף לימוד",
    printOptMavo: "כלול מבוא, קושיות ויסוד",
    printOptGlosses: "כלול כותרות צד וביאורי מונחים",
    printOptHearot: "כלול מראי מקומות (הערות)",
    printOptIyunim: "כלול עיונים והשוואות",
    printOptNotes: "כלול הערות אישיות",
    printOptTwoCol: "פריסה בשני טורים (צורת דף)",
    printDoBtn: "🖨 הדפס עכשיו",
    studyHubTitle: "הלימוד שלי — סימניות, הערות ומעקב",
    studyTabBookmarks: "סימניות",
    studyTabNotes: "הערות אישיות",
    studyTabLearned: "מעקב לימוד",
    studyTabBackup: "גיבוי ואופליין",
    exportJsonBtn: "⬇ ייצוא JSON",
    importJsonBtn: "⬆ ייבוא JSON",
    cacheOfflineBtn: "📥 הורד את כל הספר לקריאה אופליין",
    cacheOfflineProgress: (d, totalCount) =>
      `מוריד מאמרים למטמון אופליין (${String(d)}/${String(totalCount)})...`,
    cacheOfflineDone: "כל המאמרים נשמרו לקריאה אופליין!",
    shortcutsModalTitle: "קיצורי מקלדת",
    prefsThemeLabel: "ערכת צבעים",
    prefsThemeLight: "קלף",
    prefsThemeSepia: "ספיה",
    prefsThemeDark: "כהה",
    prefsFontLabel: "גופן המקור",
    prefsDensityLabel: "מרווח ורוחב",
    prefsDensityCompact: "צפוף",
    prefsDensityStandard: "רגיל",
    prefsDensitySpacious: "מרווח",
    prefsInlineRt: "פתיחת ר״ת בגוף הטקסט",
    prefsInlineTypos: "הצגת תיקוני דפוס [צ״ל] בגוף הטקסט",
    prefsQuietMarkup: "מצב דף חלק (הדגשה במעבר עכבר)",
    mistakesBtnShort: "שגיאות",
    mistakesBtnTitle: "דיווח על שגיאות ורשימת תיקונים (R)",
    mistakesModalTitle: "דיווח שגיאות ואיסוף תיקונים",
    mistakesTabReport: "דיווח חדש",
    mistakesTabEdit: "עריכת דיווח",
    mistakesTabQueue: "רשימת שגיאות",
    reportMistakeSegBtn: "🚩 דווח שגיאה בקטע",
    reportMistakeSelBtn: "🚩 דווח שגיאה",
    reportMistakeItemBtn: "🚩 דווח על שגיאה",
    mistakeLocationLabel: "מיקום והקשר",
    mistakeCategoryLabel: "קטגוריית השגיאה",
    mistakeSelectedTextLabel: "טקסט מסומן / ציטוט (אופציונלי)",
    mistakeSelectedTextPlaceholder: "הדבק או הקלד את המילה או הביטוי השגוי...",
    mistakeContextLabel: "הסבר / הקשר נוסף (אופציונלי)",
    mistakeContextPlaceholder: "תאר בקצרה מה שגוי ומה אמור להיות במקום (אופציונלי)...",
    mistakeSubmitBtn: "שמור לרשימה",
    mistakeUpdateBtn: "עדכן דיווח",
    mistakeCopyPromptBtn: (n) => `📋 העתק לפרומפט (${String(n)})`,
    mistakeCopyJsonBtn: "{ } העתק JSON",
    mistakeExportJsonBtn: "⬇ הורד JSON",
    mistakeImportJsonBtn: "⬆ ייבוא JSON",
    mistakeClearAllBtn: "🗑 נקה הכל",
    mistakeClearConfirmPrompt: (n) => `למחוק את כל ${String(n)} הדיווחים השמורים?`,
    mistakeClearConfirmBtn: "אשר מחיקה",
    mistakeFilterAll: "הכל",
    mistakeEditBtn: "ערוך",
    mistakeEmptyState:
      "אין עדיין שגיאות שמורות. ניתן לדווח מתוך כל קטע (🚩), בסימון טקסט, בחלונית מקור/עיון, בבועת ר״ת/ביאור מוצמדת או בקיצור R.",
    mistakeSavedToast: (n) => `הדיווח נשמר (סה״כ ${String(n)})`,
    mistakeUpdatedToast: "הדיווח עודכן",
    mistakeDeletedToast: "הדיווח הוסר",
    mistakeClearedToast: "רשימת השגיאות נוקתה",
    mistakeCopiedPromptToast: (n) => `הועתקו ${String(n)} דיווחים בפורמט פרומפט ללוח`,
    mistakeCopiedJsonToast: "הועתק JSON של הדיווחים ללוח",
    mistakeImportedToast: (n) => `יובאו ${String(n)} דיווחים`,
    mistakeCopyErrorToast: "לא ניתן להעתיק ללוח",
  },

  en: {
    pageTitle: "Shem MiShmuel — Interactive Study Edition | Vayeshev & Chanukah",
    brandEmblem: "SM",
    brandMain: "Shem MiShmuel",
    brandSub: "R' Shmuel Bornsztain of Sochatchov · Vocalized & Blind-Verified Edition",
    brandHomeTitle: "Return to first discourse",
    mainNavAria: "Primary navigation",
    tabReader: "Sefer Reader",
    tabReaderShort: "Reader",
    tabTopics: "Topics & Questions",
    tabTopicsShort: "Topics",
    tabSources: "Source Index",
    tabSourcesShort: "Sources",
    tabThemes: "Thematic Pathways",
    tabThemesShort: "Pathways",
    auditBtnTitle: "View Blind Verification Report & Edition Provenance",
    trustDefault: "Blind Verification Active",
    trustSummary: (m, links) => `${String(m)} Discourses · ${String(links)} Verified Links`,
    langSwitchTitle: "UI Labels Language: Hebrew / English (L)",
    nikudBtn: "Nikud",
    nikudBtnTitle: "Show / Hide Vowel Points (Nikud) in Source (N)",
    punctBtn: "Punctuation",
    punctBtnTitle: "Show / Hide Modern Punctuation & Paragraph Breaks (P)",
    subSegBadge: (_segG, subIdx, segN) => `Seg. ${String(segN ?? subIdx)}.${String(subIdx)}`,
    fontSizeAria: "Font size",
    fontDec: "A−",
    fontInc: "A+",
    fontDecTitle: "Decrease font size",
    fontIncTitle: "Increase font size",
    themeBtnTitle: "Light / Sepia / Dark Theme (T)",
    themeLightShort: "Light Mode",
    themeDarkShort: "Dark Mode",
    miniOutlineAria: "Discourse Outline",
    selectionToolbarAria: "Selection Actions",
    mobileTocTitle: "Table of Contents",
    mobileTocShort: "Contents",
    mobileDisplayShort: "Display",
    mobileDisplayTitle: "Display, Language & Verification Options",

    tocSearchPlaceholder: "Search header, opening words, year, or topic... (/)",
    tocAxisAria: "Table of Contents grouping",
    axisParsha: "Parsha & Moed",
    axisYear: "By Year",
    axisOccasions: "Occasions & 4 Parshiyos",
    axisHeaders: "Headers",
    tocAllHeaders: "All Discourse Headers",
    tocCountMaamarim: (n) => `${String(n)} ${n === 1 ? "discourse" : "discourses"}`,
    tocYearPrefix: (yrHe) => (yrHe ? `Year ${yrHe}` : "Year"),
    tocItemMeta: (mins, cits) =>
      `${String(mins)} min · ${String(cits)} ${cits === 1 ? "source" : "sources"}`,
    tocDhPrefix: "Opening:",
    tocNoMatches: "No discourses match your search.",
    tocFutureParshiyos: "Ready for incoming discourses as additional volumes are added",

    studyModeAria: "Study mode",
    modeElucidated: "Study Edition",
    modeElucidatedTitle:
      "Vocalized source text paired with per-paragraph marginal guideposts and surgical term glosses",
    modePure: "Source Text Only",
    modePureTitle:
      "Clean sefer page with hover abbreviation & term-gloss popovers and on-demand marginal notes",
    modeKinyan: "Kinyan Mode (Active)",
    modeKinyanTitle:
      "Beit Midrash active study mode: progressively reveal questions, core principle, and marginal notes",
    printBtn: "🖨 Print Study Sheet",
    printBtnTitle: "Print this discourse with its sources as a study sheet",
    loadingCorpus: "Loading Shem MiShmuel corpus...",
    loadingMaamarPrefix: "Opening discourse:",
    loadError: (msg) => `Error loading dataset: ${msg}`,

    folioCenterTitle: "Shem MiShmuel",
    folioSecYear: (secHe, _yrHe, secEn, yrNum) =>
      `${secEn ?? secHe}${yrNum !== undefined && yrNum !== null && yrNum !== 0 ? ` · ${String(yrNum)}` : ""}`,
    chapterSiblingBadge: (idx, total) => `Discourse ${String(idx)} of ${String(total)} in Chapter`,
    mavoTitle: "Discourse Introduction & Route Map (Mavo)",
    mavoOpeningAnchor: (refUi) => `Opening Source: ${refUi} ↗`,
    kinyanVeilLead: "Kinyan Mode Active:",
    kinyanVeilBody:
      "Read the primary Shem MiShmuel text and Sefaria sources first, and try to identify the questions and core principle on your own.",
    kinyanRevealMavo: "Reveal Questions & Core Yesod",
    kushyaCardTitle: "Click to highlight the question and resolution segments in the text",
    kushyaJumpHint: (fromG, toG, fromN, toNums) =>
      `Seg. ${fromN !== undefined ? String(fromN) : fromG} → ${toNums ?? toG}`,
    coreYesodLabel: "Core Principle (Yesod):",
    halachaBridgeLabel: "Halacha–Chassidus Bridge:",
    avodahTakeawayLabel: "Practical Takeaway (Avodah):",
    openSegBiur: "Show Marginal Notes",
    kinyanSegPromptPrefix: "Reflection Prompt:",
    revealSegBiur: "Reveal Marginal Notes",
    glossesStripLabel: "Term Glosses:",
    popoverAbbrTag: "Abbr:",
    popoverTypoTag: "Print Typo · Read:",
    ayenOdLabel: "See Also:",
    iyunFilterAll: "All",
    iyunCourtAll: "All Courts",
    oralTraditionBadge: "Oral Tradition",
    sefariaSegLink: "Sefaria ↗",
    sefariaSegTitle: "Open this segment on Sefaria.org",
    segPermalinkTitle: (segG, segN) => `Direct link to Segment ${segN !== undefined ? String(segN) : segG}`,
    subSegPermalinkTitle: (segG, subIdx, segN) =>
      `Direct link to Segment ${segN !== undefined ? String(segN) : segG}.${String(subIdx)}`,

    hearotHeading: "Citations & Marei Mekomos",
    badgeUnconfirmed: "○ Source Text Unavailable",
    badgeUnconfirmedTitle:
      "Full primary source text is not currently available in Sefaria or connected open Hebrew corpora",
    badgeVerifiedTitle: "Verified against primary source text",
    hearaUnavailableHint:
      "Primary source text not currently available — click for full discourse context, attribution details, and search links",
    girsaNotePrefix: "Textual Variant:",
    identifiedSourcePrefix: "Identified Source:",

    iyunimHeading: "Chassidic, Parshanut & Lomdus Parallels (Iyunim)",
    guidingQuestionPrefix: "Guiding Question:",
    oneLineNotePrefix: "Summary Note:",
    drawerParTitle: (seferUi) => `Parallel Comparison: ${seferUi}`,
    openSeferInSefaria: (seferUi) => `Open ${seferUi} on Sefaria ↗`,
    openExternalSource: "Open Source Text ↗",
    openInternalMaamar: "Open Discourse in Shem MiShmuel →",
    blindReportBtn: (tot) => `✓ Blind Verifier Audit (${String(tot)}/10)`,
    relatedThemesHeading: "Related Thematic Pathways",
    prevMaamarPrefix: "← Previous:",
    nextMaamarPrefix: "Next:",

    drawerAria: "Primary source and verification details",
    closeAria: "Close",
    drawerCitTitle: (refUi) => `Primary Source: ${refUi}`,
    drawerUnavailTitle: (refUi) => `Source Text Unavailable: ${refUi}`,
    unavailStepLabel: "Discourse Segment Summary:",
    unavailBannerHeading: "Primary Source Text Not Currently Available",
    unavailFallbackDetail:
      "Cited inside this Shem MiShmuel discourse, but the full underlying source text was not found in Sefaria or connected open Hebrew corpora.",
    unavailContextLabel: (segN) => `Context in Shem MiShmuel (Segment ${String(segN)}):`,
    unavailMetaHeading: "Captured Attribution & Catalog Details",
    unavailMetaWork: "Cited Work:",
    unavailMetaLocus: "Cited / Inferred Locus:",
    unavailMetaAuthor: "Author / Tradition:",
    unavailMetaCategory: "Category:",
    unavailMetaMode: "Citation Mode:",
    unavailMetaRole: "Role in Discourse:",
    unavailMetaRequestedRefs: "Requested Keys:",
    unavailMetaCatalogId: "Resolution Catalog ID:",
    unavailBiurLabel: "Elucidation (Biur) Excerpt:",
    unavailNotesLabel: "Scholarly & Variant Notes:",
    unavailProvidersLabel: "Corpora Checked Automatically:",
    unavailLeadsToggle: (n) => `Unverified Partial Leads for Manual Inspection (${String(n)})`,
    unavailLeadsDisclaimer:
      "These partial textual leads did not meet deterministic verification thresholds — verify manually before adopting.",
    unavailSearchLabel: "Direct Search Links to Locate Source Text:",
    unavailOtherAppearances: (n) => `Other Discourses in This Edition Citing This Source (${String(n)}):`,
    methodDeterministic: "Deterministic Exact Match",
    methodBlindAgent: "Verified by Blind Agent",
    quoteInSmLabel: (segG, segN) =>
      `Quoted in Shem MiShmuel (Segment ${segN !== undefined ? String(segN) : segG}):`,
    girsaBannerPrefix: "Textual Variant & Diyuk Note:",
    openFullChapterSefaria: "Open Full Chapter on Sefaria ↗",
    openSourceOnProvider: (prov) => `Open Source on ${prov} ↗`,
    openInProvider: (prov) => `Open in ${prov} ↗`,
    otherAppearancesLabel: (n) => `Other Discourses Citing This Source (${String(n)}):`,
    auditReceiptHeader: (aid) => `Context-Free Verifier Receipt (${aid}):`,
    auditDetChecks: (pct) => `Local Sefaria DB Check: ✓ | Character Overlap: ${String(pct)}%`,
    auditDetChecksExternal: (prov, pct) =>
      `${prov} Corpus Verification: ✓ | Character Overlap: ${String(pct)}%`,
    auditDetChecksUnavailable: "Connected Open Corpora Check: ✗ (Full source text unavailable)",
    auditIndepSummary: "Independent Target Summary:",
    sourceLicensePrefix: "Source & License:",
    editionPrefix: "Edition:",
    licensePrefix: "License:",
    modalSourceLicensesHeading: "Source Corpus Licenses & Attribution:",
    modalSourceItemsCount: (n) => `${n.toLocaleString()} items`,
    selfRefDrawerTitle: (refUi) => `Author Self-Reference: ${refUi}`,
    selfRefTargetLabel: "Earlier Discourse Excerpt in Shem MiShmuel:",
    selfRefAnchorExcerptLabel: (segG, segN) =>
      `Back-Reference Cue (Segment ${segN !== undefined ? String(segN) : segG}):`,
    selfRefSummaryLabel: "Target Discourse Summary:",
    selfRefTargetParagraphStepLabel: (segG, segN) =>
      `Relevant Paragraph (Segment ${segN !== undefined ? String(segN) : segG}):`,
    selfRefOpenHere: "Open Earlier Discourse in Shem MiShmuel →",
    selfRefOpenParagraph: (segG, segN) =>
      `Go to Relevant Paragraph (Segment ${segN !== undefined ? String(segN) : segG}) →`,
    selfRefOpenSefaria: "Open Earlier Discourse on Sefaria ↗",
    selfRefSameMaamarLabel: "Refers to an earlier passage in this discourse:",
    selfRefSharedSourcesLabel: "Shared Primary Sources:",

    drawerAuditTitle: "Context-Free Blind Verification Audit",
    auditVerifiedFallback: (aid) => `Audit record (${aid}) verified.`,
    auditIdLabel: "Audit ID:",
    auditIsolationTitle: "Strict Context Isolation:",
    auditIsolationBody:
      "The verifier received ONLY the raw Shem MiShmuel passage and the verbatim Sefaria target text — with zero access to the discourse title or the editor's draft footnote.",
    auditBlindSourceClaim: "Blind Extraction of Shem MiShmuel's Claim:",
    auditBlindTargetClaim: "Blind Extraction of Target Source's Claim:",
    auditScoreTitle: (tot) => `Blind Verifier Score: ${String(tot)}/10`,
    auditScoreBreakdown: (sa, cd, pv) =>
      `Shared Anchor: ${String(sa)}/2 · Conceptual Depth: ${String(cd)}/5 · Pedagogical Value: ${String(pv)}/3`,

    topicsHeroTitle: "Topics, Chassidic Concepts & Index of Questions",
    topicsHeroSub:
      "Systematic index of Sochatchov–Kotzk–Maharal concepts, discourse questions, and Halacha-to-Chassidus bridges across Vayeshev & Chanukah",
    subtabConcepts: "Concepts & Topics",
    subtabQuestions: "Questions & Inquiries",
    subtabBridges: "Halacha–Chassidus Bridges",
    subtabMeshalim: "Parables (Meshalim)",
    subtabLineage: "Lineage Triads",
    subtabMotifs: "Collective Sources (Sefarim)",
    collectiveMotifsHeading: "Collective Classical Sources & Recurring Kushyos Across Years",
    additionalWitnessesLabel: (n) => `Additional Classical Sources (${String(n)})`,
    motifCrossYearsLabel: (n) => `Also Discussed in Shem MiShmuel (${String(n)})`,
    collectiveBadgeLabel: (n) => `Collective · ${String(n)} sources`,
    witnessCountChip: (n) => `${String(n)} sources`,
    showExcerptLabel: "Show source excerpt",
    noMotifsFound: "No matching collective source motifs found.",
    motifRelations: {
      originator: "Earliest Source",
      independent: "Independent Witness",
      echoes_earlier: "Cites Earlier",
      same_lineage: "Related Lineage",
    },
    topicSearchPlaceholder: "Filter concepts, definitions, or questions...",
    noTopicsFound: "No matching concepts found.",
    loadingQuestions: "Collecting questions and inquiries across all discourses...",
    kindDiscourseKushya: "Discourse Question (Kushya)",
    kindParallelIyun: (seferUi) => `Chassidic Parallel (${seferUi})`,
    fromMaamarPrefix: "From:",
    loadingBridges: "Loading Halacha–Chassidus bridges...",
    bridgeMaamarPrefix: "Discourse:",
    citedViaLabel: "Cited via:",
    chainChildrenLabel: "Inner sources quoted via this link:",
    unavailableIntermediaryHint: "Intermediary source text unavailable",
    verbalDiyukBadge: (phrase) => (phrase ? `Verbal Diyuk: “${phrase}”` : "Verbal Diyuk"),
    explicitSelfRefBadge: "Explicit Author Self-Reference",
    sharedAnchorsPrefix: "Shared anchor sources:",
    lineageTriadHeading: "Lineage Triad (Root → Avnei Nezer → Shem MiShmuel)",
    triadRootLabel: "Lineage Root",
    triadAvneiNezerLabel: "Avnei Nezer (Father)",
    triadTargetLabel: "Shem MiShmuel",
    kushyaMatrixHeading: "Cross-Year Recurring Kushya Matrix",
    kushyaSingleHeading: "Discourse & Inquiry Questions",
    halachaBridgeGraphHeading: "Grouped Halacha–Chassidus Sugya Clusters",
    rarePairBridgeHeading: "Rare Co-Citation Pair Bridges",
    mashalIndexHeading: "Cross-Discourse Parables (Meshalim) Index",
    noGraphDataHint: "Knowledge Graph index is loading or not yet built.",

    sourcesHeroTitle: "Canonical Source Index",
    sourcesHeroSub:
      "Ordered canonically across Tanach, Bavli, Midrash, Zohar, Rishonim, Maharal & Chassidus — with direct Sefaria links and every expounding discourse",
    sourceSearchPlaceholder: "Search verse, tractate, daf, Midrash, or Chassidic work...",
    allSourcesPill: "All Sources",
    openInSefaria: "Open on Sefaria ↗",
    noSourcesFound: "No matching source citations found.",

    themesHeroTitle: "Thematic Pathways Across the Sefer",
    themesHeroSub:
      "Curated multi-discourse constellations across Vayeshev and Chanukah revolving around a shared conceptual axis, arranged as progressive study pathways",
    themeBadgeCount: (n) => `Thematic Pathway · ${String(n)} Discourses`,
    themeCoherenceBadge: (pct) => `✓ Verified Coherence (${String(pct)}%)`,
    themeCoreQuestion: "Shared Core Question:",
    themeChronoEvolution: "Chronological Evolution:",
    themePathwayHeading: "Recommended Study Pathway:",
    themeStepLabel: (stepNum, _stepG, roleLbl) => `Step ${String(stepNum)} · ${roleLbl}`,

    modalHeading: "Edition Provenance & Blind Verification",
    modalSourceLicense: "Primary Source & License:",
    modalPrimarySourceVal:
      "Sefer Shem MiShmuel, First Printing, Piotrków 1927–1934 (via Sefaria Open Library — Public Domain)",
    modalNikudEngine: "Vocalization Pipeline:",
    modalNikudVal: "Dicta Rabbinic Nakdan + Strict Consonant-Invariance Gate (0 spelling mutations)",
    statTotalMaamarim: "Total Discourses in Edition:",
    statTotalSegments: "Total Source & Biur Segments:",
    statLocalDbSegs: "Local Sefaria SQLite Segments:",
    statDetCitations: "Deterministically Verified Citations:",
    statBlindCitations: "Blind-Agent Verified Citations:",
    statUnavailableCitations: "Unavailable-Text Citations (in Catalog):",
    statBlindParallels: "Blind-Verified Chassidic Parallels:",
    statRejectedParallels: "Weak Parallels & Decoys Rejected:",
    statVerifiedThemes: "Verified Thematic Pathways:",

    searchBtnShort: "Search",
    searchBtnTitle: "Full-Text Corpus Search (Ctrl+K)",
    studyHubBtnShort: "My Study",
    studyHubBtnTitle: "Bookmarks, Personal Notes & Study Tracker",
    displayPrefsTitle: "Display, Typeface, Abbreviations & Density",
    focusBtn: "⤢ Focus",
    focusBtnTitle: "Focus Mode: Collapse Table of Contents (F)",
    shortcutsBtnTitle: "Keyboard Shortcuts (?)",
    prevCitTitle: "Previous Citation ([)",
    nextCitTitle: "Next Citation (])",
    dockDrawerTitle: "Dock Pane Side-by-Side",
    themeSepiaShort: "Sepia",
    markLearned: "Mark Learned",
    learnedBadge: "✓ Learned",
    returnToLabel: "↩ Return to:",
    continueReadingLabel: "Continue reading:",
    kinyanRevealAll: "Reveal All",
    kinyanResetAll: "Reset",
    kinyanPinnedPrefix: "Active Kushya:",
    copyWithCitBtn: "📋 Copy with Citation",
    highlightBtn: "🖍 Highlight",
    personalNoteBtn: "📝 Note",
    bookmarkBtn: "🔖 Bookmark",
    copiedToast: "Copied passage with citation",
    highlightAddedToast: "Highlight saved",
    noteSavedToast: "Personal note saved",
    bookmarkAddedToast: "Bookmark added",
    bookmarkRemovedToast: "Bookmark removed",
    personalNoteTitle: "Personal Margin Note",
    personalNotePlaceholder: "Write a personal hiddush, question, or note on this segment...",
    saveBtn: "Save",
    deleteBtn: "Delete",
    cancelBtn: "Cancel",
    searchModalTitle: "Full-Text Sefer Search",
    searchModalPlaceholder: "Search Hebrew words or phrases (nikud-insensitive)...",
    searchLoadingCorpus: (done, total) =>
      `Loading discourses for search (${String(done)}/${String(total)})...`,
    searchNoResults: "No matching passages found.",
    searchResultCount: (n) => `Found ${String(n)} matches`,
    printModalTitle: "Study Sheet Print Options",
    printOptMavo: "Include Mavo, Questions & Core Yesod",
    printOptGlosses: "Include Marginal & Phrase Glosses",
    printOptHearot: "Include Sources & Footnotes (He'arot)",
    printOptIyunim: "Include Chassidic Parallels (Iyunim)",
    printOptNotes: "Include Personal Notes",
    printOptTwoCol: "Two-column sefer layout",
    printDoBtn: "🖨 Print Now",
    studyHubTitle: "My Study — Bookmarks, Notes & Progress",
    studyTabBookmarks: "Bookmarks",
    studyTabNotes: "Notes",
    studyTabLearned: "Progress",
    studyTabBackup: "Backup & Offline",
    exportJsonBtn: "⬇ Export JSON",
    importJsonBtn: "⬆ Import JSON",
    cacheOfflineBtn: "📥 Download All for Offline Reading",
    cacheOfflineProgress: (d, totalCount) =>
      `Caching discourses for offline (${String(d)}/${String(totalCount)})...`,
    cacheOfflineDone: "All discourses cached for offline reading!",
    shortcutsModalTitle: "Keyboard Shortcuts",
    prefsThemeLabel: "Color Theme",
    prefsThemeLight: "Parchment",
    prefsThemeSepia: "Sepia",
    prefsThemeDark: "Dark",
    prefsFontLabel: "Makor Typeface",
    prefsDensityLabel: "Spacing & Width",
    prefsDensityCompact: "Compact",
    prefsDensityStandard: "Standard",
    prefsDensitySpacious: "Spacious",
    prefsInlineRt: "Expand Abbreviations Inline",
    prefsInlineTypos: "Show Typo Notes [צ״ל] Inline",
    prefsQuietMarkup: "Quiet Markup (Reveal on Hover)",
    mistakesBtnShort: "Mistakes",
    mistakesBtnTitle: "Report Mistakes & Review Queue (R)",
    mistakesModalTitle: "Mistake Reporter & Collection",
    mistakesTabReport: "Report Mistake",
    mistakesTabEdit: "Edit Report",
    mistakesTabQueue: "Collected Mistakes",
    reportMistakeSegBtn: "🚩 Report mistake in segment",
    reportMistakeSelBtn: "🚩 Report mistake",
    reportMistakeItemBtn: "🚩 Report mistake",
    mistakeLocationLabel: "Location & Target",
    mistakeCategoryLabel: "Mistake Category",
    mistakeSelectedTextLabel: "Quoted / Selected Text (optional)",
    mistakeSelectedTextPlaceholder: "Paste or type the affected word or phrase...",
    mistakeContextLabel: "Optional Context",
    mistakeContextPlaceholder: "Briefly describe what is wrong or what the fix should be (optional)...",
    mistakeSubmitBtn: "Save to Collection",
    mistakeUpdateBtn: "Update Report",
    mistakeCopyPromptBtn: (n) => `📋 Copy for AI (${String(n)})`,
    mistakeCopyJsonBtn: "{ } Copy JSON",
    mistakeExportJsonBtn: "⬇ Export JSON",
    mistakeImportJsonBtn: "⬆ Import JSON",
    mistakeClearAllBtn: "🗑 Clear All",
    mistakeClearConfirmPrompt: (n) => `Delete all ${String(n)} saved reports?`,
    mistakeClearConfirmBtn: "Confirm Clear",
    mistakeFilterAll: "All",
    mistakeEditBtn: "Edit",
    mistakeEmptyState:
      "No mistakes collected yet. Report from any segment (🚩), text selection, source/parallel drawer, pinned tooltip, or press R.",
    mistakeSavedToast: (n) => `Mistake saved (${String(n)} total)`,
    mistakeUpdatedToast: "Mistake updated",
    mistakeDeletedToast: "Mistake removed",
    mistakeClearedToast: "Mistake collection cleared",
    mistakeCopiedPromptToast: (n) => `Copied ${String(n)} reports for AI to clipboard`,
    mistakeCopiedJsonToast: "Copied mistakes JSON to clipboard",
    mistakeImportedToast: (n) => `Imported ${String(n)} reports`,
    mistakeCopyErrorToast: "Unable to copy to clipboard",
  },
};

export const ROLE_LABELS: Readonly<Record<UiLang, Readonly<Record<string, string>>>> = {
  he: {
    year_header: "כותרת שנה וזמן",
    opening_quote: "מקור הפתיחה",
    kushya: "קושיא ודקדוק",
    mashal: "משל והצעה",
    yesod: "הנחת היסוד",
    diyuk: "דיוק בלשון",
    development: "פיתוח הסברא",
    tirutz: "יישוב ותירוץ",
    avodah_application: "הוראה לעבודה",
    chasima: "חתימת המאמר",
  },
  en: {
    year_header: "Year & Occasion",
    opening_quote: "Opening Source",
    kushya: "Difficulty (Kushya)",
    mashal: "Parable (Mashal)",
    yesod: "Core Principle (Yesod)",
    diyuk: "Textual Nuance (Diyuk)",
    development: "Conceptual Development",
    tirutz: "Resolution (Tirutz)",
    avodah_application: "Practical Avodah",
    chasima: "Conclusion",
  },
};

export const REL_LABELS: Readonly<Record<UiLang, Readonly<Record<string, string>>>> = {
  he: {
    lineage_root: "שורש היסוד",
    parallel_synthesis: "הקבלה רעיונית",
    complementary_angle: "השלמה והרחבה",
    dialectical_contrast: "שיטה חולקת / זווית הפוכה",
    shared_mashal: "משל משותף",
    halachic_bridge: "גשר הלכתי-חסידי",
    self_cross_reference: "הפניה פנימית בשם משמואל",
  },
  en: {
    lineage_root: "Lineage Root",
    parallel_synthesis: "Conceptual Parallel",
    complementary_angle: "Complementary Angle",
    dialectical_contrast: "Dialectical Contrast",
    shared_mashal: "Shared Parable",
    halachic_bridge: "Halachic Bridge",
    self_cross_reference: "Cross-Reference in Shem MiShmuel",
  },
};

export const STREAM_LABELS_HE: Readonly<Record<string, string>> = {
  sochatchov_avnei_nezer: "בית אבא – אבני נזר / סוכטשוב",
  kotzk_gur_peshischa: "בית קוצק, פשיסחא וגור",
  izhbitz_radzin_lublin: "איזביצה, ראדזין ולובלין",
  classic_chassidus: 'חסידות קלאסית וחב"ד',
  maharal: 'תורת המהר"ל מפראג',
  kabbalah_rishonim: "קבלה, ראשונים ומחשבה",
  parshanut_aggadah: "פרשנות המקרא ואגדתא",
  lomdus_halacha: "למדנות והלכה",
  mussar_machshavah: "מוסר ומחשבה",
  intra_shem_mishmuel: "שם משמואל במקומות אחרים",
};

export const STREAM_LABELS_EN: Readonly<Record<string, string>> = {
  sochatchov_avnei_nezer: "Sochatchov (Avnei Nezer)",
  kotzk_gur_peshischa: "Peshischa · Kotzk · Gur",
  izhbitz_radzin_lublin: "Izhbitz · Radzin · Lublin",
  maharal: "Maharal of Prague",
  classic_chassidus: "Early Chassidus & Chabad",
  kabbalah_rishonim: "Kabbalah & Rishonim",
  parshanut_aggadah: "Biblical & Aggadic Exegesis",
  lomdus_halacha: "Halacha & Talmudic Analysis",
  mussar_machshavah: "Mussar & Jewish Thought",
  intra_shem_mishmuel: "Elsewhere in Shem MiShmuel",
};

export const COURT_LABELS_HE: Readonly<Record<string, string>> = {
  sochatchov: "סוכטשוב",
  kotzk: "קוצק",
  peshischa: "פשיסחא",
  gur: "גור",
  izbica: "איזביצא",
  radzin: "ראדזין",
  lublin_kozhnitz: "לובלין וקוזניץ",
  besht_maggid: "הבעש״ט והמגיד",
  chabad: "חב״ד",
  breslov: "ברסלב",
  galicia_hungary: "גליציה והונגריה",
};

export const COURT_LABELS_EN: Readonly<Record<string, string>> = {
  sochatchov: "Sochatchov",
  kotzk: "Kotzk",
  peshischa: "Peshischa",
  gur: "Gur",
  izbica: "Izbica",
  radzin: "Radzin",
  lublin_kozhnitz: "Lublin & Kozhnitz",
  besht_maggid: "Besht & Maggid",
  chabad: "Chabad",
  breslov: "Breslov",
  galicia_hungary: "Galicia & Hungary",
};

export const ERA_LABELS_EN: Readonly<Record<string, string>> = {
  pre_wwi_sochatchov: "Pre-WWI Sochatchov (1910–1914)",
  wwi_refugee_lodz: "WWI Exile in Łódź (1914–1918)",
  wwi_lodz_warsaw: "WWI Exile in Łódź (1914–1918)",
  post_wwi_poland_otwock: "Post-WWI Poland & Otwock (1919–1926)",
  post_wwi_poland: "Post-WWI Poland & Otwock (1919–1926)",
};

export const HISTORICAL_NOTES_EN: Readonly<Record<number, string>> = {
  5670: "5670 (1910): Passing of his father the Avnei Nezer and start of his leadership in Sochatchov.",
  5671: "5671 (1910–1911): First full year leading the court and yeshiva in Sochatchov.",
  5672: "5672 (1911–1912): Flourishing pre-war Sochatchov yeshiva years.",
  5673: "5673 (1912–1913): Deepening Kotzk and Sochatchov foundations across Torah and Moadim.",
  5674: "5674 (1913–1914): Final tranquil year in Sochatchov prior to World War I.",
  5675: "5675 (1914–1915): Outbreak of WWI; front lines cross Sochatchov and exile to Łódź.",
  5676: "5676 (1915–1916): Height of WWI in Łódź — strengthening inner faith amid concealment.",
  5677: "5677 (1916–1917): Wartime hardship in Poland — refining sparks of holiness through adversity.",
  5678: "5678 (1917–1918): Final year of WWI and awakening of redemptive hope.",
  5679: "5679 (1918–1919): Post-war reconstruction of Torah life in Poland.",
  5680: "5680 (1919–1920): Re-establishment of the court and expansion of halachic-Chassidic discourses.",
  5681: "5681 (1920–1921): Comprehensive cycles built upon Avnei Nezer halachic principles.",
  5682: "5682 (1921–1922): Luminous elder years — crisp synthesis of exile and redemption.",
  5683: "5683 (1922–1923): Distilled return to foundational Midrashim of Vayeshev and Shabbos Chanukah.",
  5684: "5684 (1923–1924): Expansive discourses on the inner dimension of Hallel and Hoda'ah.",
  5685: "5685 (1924–1925): Among the final years prior to the author's passing in Tevet 5686.",
  5686: "5686 (1925–1926): Final year of the author's life.",
};

export const SECTION_LABELS_EN: Readonly<Record<string, string>> = {
  introduction: "Introduction",
  bereishis: "Parshas Bereishis",
  noach: "Parshas Noach",
  "lech-lecha": "Parshas Lech Lecha",
  vayera: "Parshas Vayera",
  "chayei-sara": "Parshas Chayei Sarah",
  toldos: "Parshas Toldos",
  vayetzei: "Parshas Vayetzei",
  vayishlach: "Parshas Vayishlach",
  vayeshev: "Parshas Vayeshev",
  miketz: "Parshas Miketz",
  vayigash: "Parshas Vayigash",
  vayechi: "Parshas Vayechi",
  shemos: "Parshas Shemos",
  vaera: "Parshas Va'eira",
  bo: "Parshas Bo",
  beshalach: "Parshas Beshalach",
  yisro: "Parshas Yisro",
  mishpatim: "Parshas Mishpatim",
  terumah: "Parshas Terumah",
  tetzaveh: "Parshas Tetzaveh",
  "ki-sisa": "Parshas Ki Sisa",
  vayakhel: "Parshas Vayakhel",
  pekudei: "Parshas Pekudei",
  vayikra: "Parshas Vayikra",
  tzav: "Parshas Tzav",
  shemini: "Parshas Shemini",
  tazria: "Parshas Tazria",
  metzora: "Parshas Metzora",
  "acharei-mos": "Parshas Acharei Mos",
  kedoshim: "Parshas Kedoshim",
  emor: "Parshas Emor",
  behar: "Parshas Behar",
  bechukosai: "Parshas Bechukosai",
  bamidbar: "Parshas Bamidbar",
  nasso: "Parshas Nasso",
  behaalotecha: "Parshas Beha'aloscha",
  shelach: "Parshas Shelach",
  korach: "Parshas Korach",
  chukas: "Parshas Chukas",
  balak: "Parshas Balak",
  pinchas: "Parshas Pinchas",
  matos: "Parshas Matos",
  masei: "Parshas Masei",
  devarim: "Parshas Devarim",
  vaeschanan: "Parshas Va'eschanan",
  eikev: "Parshas Eikev",
  reeh: "Parshas Re'eh",
  shoftim: "Parshas Shoftim",
  "ki-seitzei": "Parshas Ki Seitzei",
  "ki-savo": "Parshas Ki Savo",
  nitzavim: "Parshas Nitzavim",
  vayeilech: "Parshas Vayeilech",
  haazinu: "Parshas Ha'azinu",
  "vezos-haberachah": "Parshas V'Zos HaBerachah",
  likutim: "Likutim (Addenda)",
  "erev-rosh-hashanah": "Erev Rosh Hashanah (Zechor Bris)",
  "rosh-hashanah": "Rosh Hashanah",
  "shabbat-shuvah": "Shabbos Shuvah",
  "yom-kippur": "Yom Kippur",
  sukkot: "Sukkos",
  "shabbat-chol-hamoed-sukkot": "Shabbos Chol HaMoed Sukkos",
  "hoshana-rabbah": "Hoshana Rabbah",
  "shemini-atzeret": "Shemini Atzeres & Simchas Torah",
  chanukah: "Chanukah",
  purim: "Purim",
  pesach: "Pesach & Haggadah",
  shavuot: "Shavuos",
};

export const SEFER_LABELS_EN: Readonly<Record<string, string>> = {
  "שפת אמת": "Sefat Emet",
  'חידושי הרי"ם': "Chiddushei HaRim",
  "קדושת לוי": "Kedushat Levi",
  "נועם אלימלך": "Noam Elimelech",
  "מי השילוח": "Mei HaShiloach",
  "בית יעקב": "Beit Yaakov (Izhbitz)",
  "פרי צדיק": "Pri Tzadik",
  "צדקת הצדיק": "Tzidkat HaTzadik",
  "בני יששכר": "Bnei Yissaschar",
  "דגל מחנה אפרים": "Degel Machaneh Ephraim",
  "מאור עינים": "Me'or Einayim",
  "אוהב ישראל": "Ohev Yisrael",
  "מאור ושמש": "Maor VaShemesh",
  "תפארת שלמה": "Tiferet Shlomo",
  "תורה אור": "Torah Or",
  "לקוטי תורה": "Likkutei Torah",
  "ליקוטי תורה": "Likkutei Torah",
  'לקוטי מוהר"ן': "Likkutei Moharan",
  'ליקוטי מוהר"ן': "Likkutei Moharan",
  "נר מצוה": "Ner Mitzvah",
  "גבורות ה'": "Gevurot Hashem",
  "תפארת ישראל": "Tiferet Yisrael",
  "נצח ישראל": "Netzach Yisrael",
  "גור אריה": "Gur Aryeh",
  'חידושי אגדות מהר"ל': "Chiddushei Aggadot (Maharal)",
  "אור חדש": "Or Chadash",
  "אבני נזר": "Avnei Nezer",
  "אגלי טל": "Eglei Tal",
  "סוד ישרים": "Sod Yesharim",
  "רסיסי לילה": "Resisei Layla",
  "עבודת ישראל": "Avodat Yisrael",
  "באר מים חיים": "Be'er Mayim Chaim",
  "ישמח משה": "Yismach Moshe",
  "תולדות יעקב יוסף": "Toldot Yaakov Yosef",
  "תניא": "Tanya",
  "דרך מצותיך": "Derekh Mitzvotekha",
  'שני לוחות הברית (של"ה)': "Shelah HaKadosh (Shnei Luchot HaBrit)",
  "דרך חיים": "Derekh Chayim (Maharal)",
  "נתיבות עולם": "Netivot Olam (Maharal)",
  "שער הפסוקים": "Sha'ar HaPesukim",
  "פרי עץ חיים": "Pri Etz Chaim",
  "שער הכוונות": "Sha'ar HaKavanot",
  "שער הגלגולים": "Sha'ar HaGilgulim",
  "ספר הליקוטים": "Sefer HaLikkutim",
  "עץ חיים": "Etz Chaim",
  "פרדס רימונים": "Pardes Rimmonim",
  "תומר דבורה": "Tomer Devorah",
  "זוהר חדש": "Zohar Chadash",
  "תיקוני זוהר": "Tikkunei Zohar",
  "אור החיים": "Or HaChaim",
  "כלי יקר": "Kli Yakar",
  "ספורנו": "Sforno",
  "רבנו בחיי": "Rabbeinu Bahya",
  'רמב"ן': "Ramban",
  "משך חכמה": "Meshech Chokhmah",
  "העמק דבר": "Haamek Davar",
  "פנים יפות": "Panim Yafot",
  "עקידת יצחק": "Akeidat Yitzchak",
  "חובות הלבבות": "Chovot HaLevavot",
  "ספר העיקרים": "Sefer HaIkkarim",
  "ספר הכוזרי": "Sefer HaKuzari",
  'דרשות הר"ן': "Derashot HaRan",
  "מסילת ישרים": "Mesillat Yesharim",
  "דרך ה'": "Derekh Hashem",
  "דעת תבונות": "Da'at Tevunot",
  "נפש החיים": "Nefesh HaChayim",
};

export const AUTHOR_LABELS_EN: Readonly<Record<string, string>> = {
  'מהר"ל מפראג': "Maharal of Prague",
  "רבי יהודה אריה לייב אלתר מגור": "R' Yehudah Aryeh Leib Alter of Gur",
  "רבי יהודה אריה לייב מאלתר מגור": "R' Yehudah Aryeh Leib Alter of Gur",
  "רבי יצחק מאיר אלתר מגור": "R' Yitzchak Meir Alter of Gur",
  "רבי יצחק מאיר מאלתר מגור": "R' Yitzchak Meir Alter of Gur",
  "רבי לוי יצחק מברדיטשוב": "R' Levi Yitzchak of Berditchev",
  "רבי אלימלך מליז'נסק": "R' Elimelech of Lizhensk",
  "רבי מרדכי יוסף ליינר מאיזביצא": "R' Mordechai Yosef Leiner of Izhbitz",
  "רבי מרדכי יוסף מאיזביצא": "R' Mordechai Yosef Leiner of Izhbitz",
  "רבי יעקב ליינר מאיזביצא": "R' Yaakov Leiner of Izhbitz",
  "רבי צדוק הכהן מלובלין": "R' Tzaddok HaKohen of Lublin",
  "רבי צבי אלימלך מדינוב": "R' Tzvi Elimelech of Dinov",
  "רבי משה חיים אפרים מסדילקוב": "R' Moshe Chaim Ephraim of Sudylkov",
  "רבי מנחם נחום מטשרנוביל": "R' Menachem Nachum of Chernobyl",
  "רבי אברהם יהושע השיל מאפטא": "R' Avraham Yehoshua Heschel of Apta",
  "רבי קלונימוס קלמן אפשטיין מקראקא": "R' Kalonymus Kalman Epstein of Cracow",
  "רבי קלונימוס קלמן הלוי מקראקא": "R' Kalonymus Kalman Epstein of Cracow",
  "רבי שלמה הכהן מראדומסק": "R' Shlomo HaKohen of Radomsk",
  "רבי שלמה הכהן מרדומסק": "R' Shlomo HaKohen of Radomsk",
  "רבי שניאור זלמן מלאדי (בעל התניא)": "R' Shneur Zalman of Liadi",
  "רבי שניאור זלמן מלאדי": "R' Shneur Zalman of Liadi",
  "רבי נחמן מברסלב": "R' Nachman of Breslov",
  "רבי אברהם בורנשטיין מסוכטשוב": "R' Avraham Bornsztain of Sochatchov",
  "רבי גרשון חנוך הניך ליינר מרדזין": "R' Gershon Chanoch Henoch Leiner of Radzin",
  "רבי ישראל הופשטיין מקוז'ניץ": "Maggid of Kozhnitz (R' Yisrael Hopstein)",
  "רבי חיים טירר מטשרנוביץ": "R' Chaim Tirer of Chernowitz",
  "רבי משה טייטלבוים מאוהעל": "R' Moshe Teitelbaum of Ujhely",
  "רבי יעקב יוסף מפולנאה": "R' Yaakov Yosef of Polonne",
  "רבי מנחם מנדל שניאורסון מליובאוויטש (צמח צדק)": "Tzemach Tzedek (R' Menachem Mendel of Lubavitch)",
  'רבי ישעיה הורוויץ (השל"ה הקדוש)': "Shelah HaKadosh (R' Yeshayah Horowitz)",
  'רבי חיים ויטאל (מהרח"ו משם האריז"ל)': "R' Chaim Vital (from the Arizal)",
  'רבי משה קורדובירו (הרמ"ק)': "Ramak (R' Moshe Cordovero)",
  "תורת הסוד והזוהר": "Zohar & Kabbalistic Tradition",
  "רבי חיים בן עטר": "Or HaChaim (R' Chaim ibn Attar)",
  "רבי שלמה אפרים מלונטשיץ": "Kli Yakar (R' Shlomo Ephraim of Luntschitz)",
  "רבי עובדיה ספורנו": "R' Ovadiah Sforno",
  "רבנו בחיי בן אשר": "Rabbeinu Bahya ben Asher",
  'רבי משה בן נחמן (הרמב"ן)': "Ramban (Nachmanides)",
  "רבי מאיר שמחה הכהן מדווינסק": "Meshech Chokhmah (R' Meir Simchah of Dvinsk)",
  "הנצי\"ב מוולוז'ין": "Netziv of Volozhin (R' Naftali Tzvi Yehudah Berlin)",
  "רבי פנחס הלוי הורוויץ (בעל ההפלאה)": "Baal HaFla'ah (R' Pinchas HaLevi Horowitz)",
  "רבי יצחק עראמה": "R' Yitzchak Arama",
  "רבנו בחיי אבן פקודה": "Rabbeinu Bahya ibn Pakuda",
  "רבי יוסף אלבו": "R' Yosef Albo",
  "רבי יהודה הלוי": "R' Yehudah HaLevi",
  'רבנו נסים בן ראובן (הר"ן)': "Ran (Rabbeinu Nissim of Girona)",
  'רבי משה חיים לוצאטו (הרמח"ל)': "Ramchal (R' Moshe Chaim Luzzatto)",
  "רבי חיים מוולוז'ין": "R' Chaim of Volozhin",
};

export const EXTERNAL_REF_LABELS_EN: Readonly<Record<string, string>> = {
  'ספר מצוות גדול (סמ"ג)': "Sefer Mitzvot Gadol (Semag)",
  "אבני נזר (מסורת בית אבא)": "Avnei Nezer (Sochatchov Tradition)",
  "אגלי טל (רבי אברהם בורנשטיין מסוכטשוב)": "Eglei Tal (R' Avraham Bornsztain)",
  "פנים יפות (רבי פנחס הלוי הורוויץ)": "Panim Yafot (R' Pinchas Horowitz)",
  "רות רבה": "Ruth Rabbah",
  "ספר אבודרהם": "Sefer Abudraham",
  'ליקוטי תורה להאריז"ל': "Likkutei Torah (Arizal)",
  "פני יהושע על שבת כ״א ע״ב": "Pnei Yehoshua on Shabbat 21b",
  'שלחן ערוך האר"י (הלכות תפילין)': "Shulchan Arukh HaAri (Laws of Tefillin)",
  "אבני נזר": "Avnei Nezer",
  "אבני נזר (הגדה של פסח)": "Avnei Nezer (Passover Haggadah)",
  "אבני נזר על התורה": "Avnei Nezer on the Torah",
  'אדמו"ר מקוצק': "Kotzker Rebbe (R' Menachem Mendel of Kotzk)",
  "אוצר מדרשים, חנוכה": "Otzar Midrashim, Chanukah",
  "אור תורה למגיד ממעזריטש": "Ohr Torah (Maggid of Mezeritch)",
  'ב"ח, אורח חיים תר״ע': "Bach, Orach Chaim 670",
  "בוצינא דנהורא": "Butzina DiNehora (R' Baruch of Medzhybizh)",
  "בעל הטורים על בראשית ל״ז:כ״ג:א׳": "Baal HaTurim on Genesis 37:23:1",
  "בעל שם טוב": "Baal Shem Tov",
  "ברכת את צמח דוד (תפילת שמונה עשרה)": "Et Tzemach David Blessing (Amidah)",
  "ברכת המזון (נוסח אשכנז)": "Grace After Meals (Birkat HaMazon, Ashkenaz)",
  "ברכת מודים (תפילת שמונה עשרה)": "Modim Blessing (Amidah)",
  'דברי חז"ל': "Words of the Sages (Chazal)",
  "דרישה, יורה דעה רס״ה": "Derishah, Yoreh Deah 265",
  "הגדה של פסח (אנוס על פי הדיבור)": "Passover Haggadah (Compelled by Divine Decree)",
  "החוזה מלובלין": "The Seer of Lublin (R' Yaakov Yitzchak Horowitz)",
  "המגיד ממעזריטש": "The Maggid of Mezeritch (R' Dov Ber)",
  'השגות הרמב"ן על ספר המצוות, שורש א׳': "Ramban's Hasagot on Sefer HaMitzvot, Principle 1",
  "זוהר הקדוש": "Zohar HaKadosh",
  "זוהר הקדוש ח״א דף ב׳ ע״ב": "Zohar HaKadosh, Vol. 1, 2b",
  "זוהר הקדוש ח״א דף נ״ט ע״ב": "Zohar HaKadosh, Vol. 1, 59b",
  "זוהר הקדוש ח״א דף קכ״ב ע״א": "Zohar HaKadosh, Vol. 1, 122a",
  "זוהר הקדוש ח״א דף קל״ז ע״ב": "Zohar HaKadosh, Vol. 1, 137b",
  "זוהר הקדוש ח״א דף קע״א ע״ב": "Zohar HaKadosh, Vol. 1, 171b",
  "זוהר הקדוש ח״א דף קע״ד ע״ב": "Zohar HaKadosh, Vol. 1, 174b",
  "זוהר הקדוש ח״א דף ק״פ ע״א": "Zohar HaKadosh, Vol. 1, 180a",
  "זוהר הקדוש ח״א דף רל״ה ע״ב": "Zohar HaKadosh, Vol. 1, 235b",
  "זוהר הקדוש ח״ב דף ל״ד ע״א": "Zohar HaKadosh, Vol. 2, 34a",
  "זוהר הקדוש ח״ב דף פ״ה ע״א": "Zohar HaKadosh, Vol. 2, 85a",
  "זוהר הקדוש ח״ג דף מ״ו ע״ב": "Zohar HaKadosh, Vol. 3, 46b",
  "זוהר הקדוש ח״ג דף צ״ה ע״א": "Zohar HaKadosh, Vol. 3, 95a",
  "זוהר הקדוש, וירא י״ב:א׳": "Zohar HaKadosh, Vayera 12:1",
  "זוהר הקדוש, וירא י״ב:ב׳": "Zohar HaKadosh, Vayera 12:2",
  "זוהר הקדוש, וישלח ג׳:א׳": "Zohar HaKadosh, Vayishlach 3:1",
  "זוהר הקדוש, ויקהל ל״ד:שצ״ז": "Zohar HaKadosh, Vayakhel 34:397",
  "זוהר הקדוש, שלח לך": "Zohar HaKadosh, Shelach Lekha",
  "זוהר חדש, פרשת וישב א׳": "Zohar Chadash, Vayeshev 1",
  "זמירות שבת": "Shabbos Zemirot",
  "חובות הלבבות, שער יחוד המעשה ה׳": "Chovot HaLevavot, Gate of Unity of Action 5",
  "חידושי אגדות על נדה ל׳ ע״ב": "Chiddushei Aggadot (Maharal) on Niddah 30b",
  "חידושי אגדות על שבת כ״ג ע״ב": "Chiddushei Aggadot (Maharsha) on Shabbat 23b",
  "חידושי אגדות על שבת ל״ג ע״ב": "Chiddushei Aggadot (Maharal) on Shabbat 33b",
  "חידושי אגדות, שבת כ״א ע״ב": "Chiddushei Aggadot (Maharal) on Shabbat 21b",
  'חידושי הר"ן על שבת כ״ב ע״ב': "Chiddushei HaRan on Shabbat 22b",
  'חידושי הרי"ם': "Chiddushei HaRim",
  'חידושי הרי"ם על התורה, וארא': "Chiddushei HaRim on the Torah, Vaera",
  'חידושי הרשב"א על תענית ט״ו ע״א': "Chiddushei HaRashba on Taanit 15a",
  'טעמי המצות להרדב"ז': "Ta'amei HaMitzvot (Radbaz)",
  "יומא כ״ח ע״ב": "Yoma 28b",
  "כוונת המקוה להאר\"י": "Kavanat HaMikveh (Arizal)",
  'כתבי האריז"ל': "Writings of the Arizal (Kitvei HaAri)",
  "כתובות ג׳ ע״ב": "Ketubot 3b",
  "מאמר חקור דין": "Maamar Chikur Din (Rama MiPano)",
  "מאמר קדמונים (שאלת חכם חצי תשובה)": "Proverb of the Sages (Asking Wisely Is Half the Answer)",
  "מגלה עמוקות, וישב": "Megalleh Amukkot, Vayeshev",
  "מדרש משלי א׳:כ׳": "Midrash Mishlei 1:20",
  "מדרש תנחומא, האזינו ח׳": "Midrash Tanchuma, Haazinu 8",
  'מהר"י וייל קכ״ה': "Responsa Mahari Weil 125",
  'מהר"ל מפראג': "Maharal of Prague",
  "מחזור ראש השנה": "Rosh Hashanah Machzor",
  "מכילתא דרבי ישמעאל ט״ו:א׳": "Mekhilta DeRabbi Yishmael 15:1",
  "מכילתא דרבי ישמעאל כ׳:ב׳": "Mekhilta DeRabbi Yishmael 20:2",
  "מכילתא דרבי ישמעאל, מסכתא דבחדש ז׳": "Mekhilta DeRabbi Yishmael, Tractate BaChodesh 7",
  "מכילתא דרבי ישמעאל, מסכתא דפסחא ט׳": "Mekhilta DeRabbi Yishmael, Tractate Pisha 9",
  "מלחמת השם על שבת ט׳ ע״ב": "Milchemet Hashem (Ramban) on Shabbat 9b (Rif)",
  'מצודת דוד להרדב"ז': "Metzudat David (Radbaz)",
  "נוסח הנרות הללו": "HaNerot Halalu Liturgy",
  "סידור האר\"י": "Siddur HaAri",
  "סידורים": "Traditional Prayerbooks (Siddurim)",
  "ספר המדות לאריסטו": "Nicomachean Ethics (Aristotle)",
  "ספר העיטור": "Sefer HaIttur",
  "ספר חקור דין": "Sefer Chikur Din (Rama MiPano)",
  "ספר יוסיפון": "Sefer Yosippon",
  'ספר מצוות גדול (סמ"ג), הלכות חנוכה': "Sefer Mitzvot Gadol (Semag), Laws of Chanukah",
  "ספרא, בחוקותי ח׳:ז׳": "Sifra, Bechukotai 8:7",
  "ספרי חסידות (דורשי רשומות)": "Chassidic Works (Dorshei Reshumot)",
  "ספרי קבלה": "Kabbalistic Works",
  "ספרי קבלה וחסידות": "Kabbalistic & Chassidic Works",
  "עבודת ישראל": "Avodat Yisrael (Maggid of Kozhnitz)",
  "עשרה מאמרות": "Asarah Maamarot (Rama MiPano)",
  "פיוט יום ליבשה (רבי יהודה הלוי)": "Piyyut Yom LeYabasha (R' Yehuda HaLevi)",
  "פיוט לכה דודי": "Lekha Dodi (Kabbalat Shabbat Piyyut)",
  "פיוט מוסף לשבת שקלים": "Piyyut for Musaf, Shabbat Shekalim",
  "פיוט מעוז צור": "Maoz Tzur Piyyut",
  'פירוש הרמ"ז': "Commentary of the Ramaz (R' Moshe Zacuto)",
  'פירוש הרמ"ז על הזוהר': "Ramaz Commentary on the Zohar",
  'פירוש הרמב"ן על שיר השירים': "Ramban Commentary on Song of Songs",
  'פירוש רש"י על בראשית רבה': "Commentary on Bereishit Rabbah (Attributed to Rashi)",
  "פנים יפות": "Panim Yafot (R' Pinchas Horowitz)",
  "פסיקתא רבתי כ״ב:ו׳": "Pesikta Rabbati 22:6",
  "פרי עץ חיים": "Peri Etz Chaim",
  "פרי עץ חיים, שער ראש חודש": "Peri Etz Chaim, Gate of Rosh Chodesh",
  "קול שמחה": "Kol Simchah (R' Simchah Bunim of Peshischa)",
  'ריטב"א על שבת כ״א ע״ב': "Ritva on Shabbat 21b",
  'רמב"ם, הלכות חובל ומזיק ז׳:ז׳': "Mishneh Torah, Wounding and Damaging 7:7",
  'רמב"ם, הלכות תמורה ד׳:י״ג': "Mishneh Torah, Substituted Offerings 4:13",
  'רמב"ן על במדבר ל״א:י״ז': "Ramban on Numbers 31:17",
  'רמב"ן על בראשית א׳:ב׳': "Ramban on Genesis 1:2",
  "שאגת אריה נ״ג": "Responsa Sha'agat Aryeh 53",
  'שו"ת הרשב"א ח"ד קפ״ז': "Responsa HaRashba, Part IV, 187",
  "שער הכוונות, דרושי חנוכה": "Sha'ar HaKavanot, Chanukah Discourses",
  "שער הכוונות, דרושי ראש חודש": "Sha'ar HaKavanot, Rosh Chodesh Discourses",
  "שער הפסוקים, וישב": "Sha'ar HaPesukim, Vayeshev",
  "שער הפסוקים, פרשת שמיני": "Sha'ar HaPesukim, Shemini",
  "שער הפסוקים, שמות": "Sha'ar HaPesukim, Shemot",
  "שערי אורה, שער א׳": "Sha'arei Orah, Gate 1",
  "תוספות על שבת כ״א ע״ב:א׳:א׳": "Tosafot on Shabbat 21b:1:1",
  "תוספות על שבת כ״ב ע״א:ג׳": "Tosafot on Shabbat 22a:3",
  "תעלומות חכמה על קהלת ט׳:א׳": "Taalumot Chokhmah on Ecclesiastes 9:1",
  "תפילת הלל": "Hallel Liturgy",
  "תפילת מוסף למועדים": "Festival Musaf Liturgy",
  "תפילת מוסף לשבת": "Shabbos Musaf Liturgy",
  "תפילת על הנסים": "Al HaNissim Prayer",
  "תפילת תחנון": "Tachanun Liturgy",
};

export const OCCASION_BUCKET_LABELS_EN: Readonly<
  Record<string, { readonly label: string; readonly desc: string }>
> = {
  shabbos_chanukah: {
    label: "Shabbos Chanukah (Vayeshev & Chanukah)",
    desc: "Discourses delivered when Parshas Vayeshev coincides with Shabbos Chanukah.",
  },
  rosh_chodesh_tevet: {
    label: "Rosh Chodesh Tevet in Chanukah",
    desc: "Rosh Chodesh Tevet discourses & the Avnei Nezer's teachings on rectifying the winter months.",
  },
  zot_chanukah: {
    label: "Zot Chanukah (The Eighth Day)",
    desc: "Discourses for the eighth day of Chanukah and its lasting spiritual seal.",
  },
  erev_motzaei_shabbos: {
    label: "Erev & Motzaei Shabbos",
    desc: "Discourses for Friday afternoon and Saturday night.",
  },
  brit_milah_vayeshev: {
    label: "Brit Milah & Third Day",
    desc: "Discourses delivered at a Brit Milah and on the third day after circumcision.",
  },
  nerot_1_to_8: {
    label: "Chanukah Nights (Nights 1–8)",
    desc: "Evening discourses arranged across the eight nights of Chanukah.",
  },
  arba_parshiyos_index: {
    label: "Arba Parshiyos (Shekalim · Zachor · Parah · HaChodesh)",
    desc: "Dedicated Table of Contents axis for the Four Special Parshiyos.",
  },
};

export const CORPUS_LABELS_EN: Readonly<Record<string, string>> = {
  tanach: "Tanach",
  bavli: "Talmud Bavli",
  yerushalmi: "Talmud Yerushalmi",
  mishnah_tosefta: "Mishnah & Tosefta",
  midrash_aggadah: "Midrash Chazal",
  midrash_halacha: "Halachic Midrash",
  zohar_kabbalah: "Zohar & Kabbalah",
  rishonim: "Rishonim & Poskim",
  maharal: "Maharal of Prague",
  chassidus_acharonim: "Chassidus & Acharonim",
};

export const FACET_LABELS_EN: Readonly<Record<string, string>> = {
  yosf_and_shvatim: "Yosef, Yaakov & the Tribes",
  ner_chanukah_and_yavan: "Chanukah, Menorah & Greece",
  shabbos_and_zmanim: "Shabbos, Rosh Chodesh & Moadim",
  halacha_and_lomdus: "Halacha & Lomdus in Chassidus",
  avodas_hashem_and_nefesh: "Avodas Hashem & Inner Life",
  metaphysics_and_briah: "Creation & Divine Governance",
};

export const PATHWAY_ROLE_LABELS_EN: Readonly<Record<string, string>> = {
  foundational_yesod: "Foundational Principle",
  deepening_mechanism: "Deepening the Mechanism",
  dialectical_tension: "Dialectical Expansion",
  moed_application: "Festival Synthesis",
  avodah_culmination: "Practical Culmination",
};

export const APPEARANCE_ROLE_EN: Readonly<Record<string, string>> = {
  opening_catalyst: "Opening Source",
  kushya_target: "Focus of Kushya",
  diyuk_wording: "Textual Nuance (Diyuk)",
  proof_text: "Proof Text",
  resolved_contradiction: "Reconciled Verse",
  supporting_illustration: "Supporting Illustration",
  lineage_root: "Lineage Root",
  parallel_synthesis: "Conceptual Parallel",
  complementary_angle: "Complementary Angle",
  dialectical_contrast: "Dialectical Contrast",
  shared_mashal: "Shared Parable",
};

export interface LocalizedPair {
  readonly he: string;
  readonly en: string;
}

export const PROVIDER_LABELS: Readonly<Record<string, LocalizedPair>> = {
  sefaria: { he: "ספריא", en: "Sefaria" },
  wikisource_he: { he: "ויקיטקסט העברי", en: "Hebrew Wikisource" },
  jewishbooks: { he: "אוצר הספרים היהודי", en: "JewishBooks Wiki" },
  dicta_library: { he: "ספריית דיקטה", en: "Dicta Library" },
  otzaria: { he: "אוצריא", en: "Otzaria" },
  alhatorah: { he: "על התורה", en: "AlHaTorah" },
  hebrewbooks: { he: "היברובוקס", en: "HebrewBooks" },
  chabadlibrary: { he: 'ספריית חב"ד', en: "ChabadLibrary" },
  daat: { he: "אתר דעת", en: "Daat Library" },
  benyehuda: { he: "פרויקט בן-יהודה", en: "Project Ben-Yehuda" },
  opensiddur: { he: "סידור פתוח", en: "Open Siddur" },
  tashma: { he: "תא שמע", en: "Tashma Library" },
  curated_print: { he: "מהדורה מודפסת", en: "Curated Print" },
  unavailable: { he: "לא זמין", en: "Unavailable" },
};

export const CATEGORY_LABELS: Readonly<Record<string, LocalizedPair>> = {
  tanach: { he: 'תנ"ך', en: "Tanach" },
  bavli: { he: "תלמוד בבלי", en: "Talmud Bavli" },
  yerushalmi: { he: "תלמוד ירושלמי", en: "Talmud Yerushalmi" },
  mishnah_tosefta: { he: "משנה ותוספתא", en: "Mishnah & Tosefta" },
  midrash_aggadah: { he: "מדרש ואגדה", en: "Midrash Aggadah" },
  midrash_halacha: { he: "מדרש הלכה", en: "Midrash Halacha" },
  zohar_kabbalah: { he: "זוהר וקבלה", en: "Zohar & Kabbalah" },
  rishonim: { he: "ראשונים", en: "Rishonim" },
  maharal: { he: 'ספרי מהר"ל', en: "Maharal" },
  acharonim_chassidus: { he: "אחרונים וחסידות", en: "Acharonim & Chassidus" },
};

export const CITATION_MODE_LABELS: Readonly<Record<string, LocalizedPair>> = {
  direct_quote: { he: "ציטוט מפורש", en: "Direct Quote" },
  paraphrase: { he: "פרפרזה / תוכן הדברים", en: "Paraphrase" },
  explicit_locus: { he: "ציון מקום מפורש", en: "Explicit Locus" },
  implicit_allusion: { he: "רמז ענייני", en: "Implicit Allusion" },
  composite_quote: { he: "ציטוט משולב", en: "Composite Quote" },
};

export const USAGE_ROLE_LABELS: Readonly<Record<string, LocalizedPair>> = {
  opening_catalyst: { he: "פתיחת המאמר והיסוד", en: "Opening Catalyst" },
  kushya_target: { he: "יסוד לקושיה", en: "Kushya Target" },
  diyuk_wording: { he: "דיוק בלשון", en: "Verbal Diyuk" },
  proof_text: { he: "ראיה למהלך", en: "Proof Text" },
  resolved_contradiction: { he: "יישוב סתירה", en: "Resolved Contradiction" },
  supporting_illustration: { he: "סיוע והמחשה", en: "Supporting Illustration" },
};

export const PROVIDER_CHECK_STATUS_LABELS: Readonly<Record<string, LocalizedPair>> = {
  not_found: { he: "לא נמצא במאגר", en: "Not Found" },
  no_confident_match: { he: "ללא התאמה מובהקת", en: "No Confident Match" },
  skipped_offline: { he: "לא נבדק ברשת", en: "Skipped (Offline)" },
  error: { he: "שגיאת חיבור", en: "Fetch Error" },
};

export function getUiStrings(lang: UiLang): UiStrings {
  return UI_STRINGS[lang];
}

export function getUiDir(lang: UiLang): "ltr" | "rtl" {
  return lang === "en" ? "ltr" : "rtl";
}

export function sectionTitleUi(lang: UiLang, secId: string, fallbackHe: string): string {
  return lang === "en" ? SECTION_LABELS_EN[secId] || fallbackHe : fallbackHe;
}

export function eraLabelUi(lang: UiLang, eraCode: string, fallbackHe: string): string {
  return lang === "en" ? ERA_LABELS_EN[eraCode] || fallbackHe : fallbackHe;
}

export function seferTitleUi(seferHe: string): string {
  return seferHe;
}

export function authorNameUi(lang: UiLang, authorHe: string): string {
  return lang === "en" ? AUTHOR_LABELS_EN[authorHe] || authorHe : authorHe;
}

export function providerLabelUi(lang: UiLang, provider: string | null | undefined): string {
  if (!provider) return "";
  const row = PROVIDER_LABELS[provider];
  if (!row) return provider;
  return lang === "en" ? row.en : row.he;
}

export function enumLabelUi(
  lang: UiLang,
  map: Readonly<Record<string, LocalizedPair>>,
  key: string | null | undefined,
): string {
  if (!key) return "";
  const row = map[key];
  if (!row) return key;
  return lang === "en" ? row.en : row.he;
}

export function formatOccasionUi(
  lang: UiLang,
  labelHe: string,
  yearNum?: number | null,
  yearHe = "",
): string {
  return formatOccasionLabel(labelHe, yearNum, yearHe, lang);
}

export function yearDisplayUi(lang: UiLang, yrHe: string, yrNum?: number | null): string {
  return lang === "en" ? (yrNum !== undefined && yrNum !== null && yrNum !== 0 ? String(yrNum) : yrHe) : yrHe;
}

export function streamLabelUi(
  lang: UiLang,
  targetWork?: { readonly intellectual_stream?: string; readonly stream_label_he?: string } | null,
): string {
  const s = targetWork?.intellectual_stream || "";
  if (lang === "en") return STREAM_LABELS_EN[s] || targetWork?.stream_label_he || s;
  return targetWork?.stream_label_he || STREAM_LABELS_HE[s] || s;
}

export function courtLabelUi(lang: UiLang, courtId?: string | null): string {
  if (!courtId) return "";
  if (lang === "en") return COURT_LABELS_EN[courtId] || courtId;
  return COURT_LABELS_HE[courtId] || courtId;
}

export { formatRefUi };
