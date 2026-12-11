/**
 * Shem MiShmuel — Interactive Elucidated Sefer Engine
 * Vite-Bundled Static ES Module with Complete Hebrew / English UI Localization
 * and Explicit `dir="ltr"` Isolation on All English-Labeled UI Elements
 */

import {
  createRouter,
  parseRevealedParam,
  serializeRevealedSet,
} from "./router.js";
import { attachBottomSheetSwipe } from "./bottom-sheet.js";
import {
  esc,
  formatOccasionLabel,
  formatRefUi,
  getNumberedCitations,
  inferAuditSectionFromId,
  intToGematria,
  isSourceTextUnavailable,
  resolveCitationParam,
  safeHttpUrl,
  setsEqual,
} from "./ui-helpers.js";
import {
  highlightCitationExcerpt,
  buildCenteredExcerptPreview,
} from "./citation-highlight.js";
import {
  stripDiacriticsOnly,
  matchesQuery,
  findFullTextMatch,
} from "./search-matcher.js";
import {
  isMaamarLearned,
  toggleMaamarLearned,
  getLearnedSet,
  getBookmarks,
  isSegmentBookmarked,
  toggleSegmentBookmark,
  getAllNotes,
  getSegmentNote,
  saveSegmentNote,
  getSegmentHighlights,
  addSegmentHighlight,
  removeSegmentHighlight,
  getLastRead,
  setLastRead,
  exportStudyData,
  importStudyData,
} from "./study-store.js";
import {
  MISTAKE_CATEGORIES,
  getMistakeCategoryLabel,
  getMistakes,
  getMistakeCount,
  getSegmentMistakeCount,
  addMistake,
  updateMistake,
  removeMistake,
  clearMistakes,
  formatMistakesForPrompt,
  exportMistakesJson,
  importMistakesJson,
  locateSelectionInSource,
} from "./mistake-store.js";

const BASE_PATH = import.meta.env.BASE_URL.replace(/\/+$/, "");
const router = createRouter({ basePath: BASE_PATH });

const savedLang = (() => {
  try {
    const v = localStorage.getItem("sm_ui_lang");
    return v === "en" || v === "he" ? v : "he";
  } catch {
    return "he";
  }
})();

const savedPunct = (() => {
  try {
    const v = localStorage.getItem("sm_show_punct");
    return v === null ? true : v === "true";
  } catch {
    return true;
  }
})();

const savedNikud = (() => {
  try {
    const v = localStorage.getItem("sm_show_nikud");
    return v === null ? true : v === "true";
  } catch {
    return true;
  }
})();

const savedFontScale = (() => {
  try {
    const n = parseFloat(localStorage.getItem("sm_font_scale"));
    return !Number.isNaN(n) && n >= 0.82 && n <= 1.35 ? n : 1.0;
  } catch {
    return 1.0;
  }
})();

const savedPref = (key, allowed, fallback) => {
  try {
    const v = localStorage.getItem(key);
    return allowed.includes(v) ? v : fallback;
  } catch {
    return fallback;
  }
};

const savedBoolPref = (key, fallback = false) => {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v === "true";
  } catch {
    return fallback;
  }
};

const THEME_COLORS = {
  light: "#f6f1e7",
  sepia: "#f2e7d3",
  dark: "#1b1916",
};

const state = {
  manifest: null,
  toc: null,
  topics: null,
  sources: null,
  themes: null,
  graph: null,
  graphReady: Promise.resolve(),
  collectiveMotifs: null,
  collectiveMotifsById: {},
  collectiveMotifsReady: Promise.resolve(),
  auditsById: {},
  auditShardIndex: null,
  auditShardPromises: new Map(),
  auditShardsLoaded: new Set(),
  auditsReady: Promise.resolve(),
  unresolvedById: {},
  unresolvedByCitId: {},
  unresolvedBySourceKey: {},
  unresolvedReady: Promise.resolve(),
  maamarCache: {},
  flatTocList: [],
  tocById: {},

  uiLang: savedLang, // "he" | "en"
  activeView: "reader",
  tocAxis: "parsha",
  tocQuery: "",
  collapsedTocGroups: new Set(),
  studyMode: "elucidated", // "elucidated" | "pure" | "kinyan"
  showNikud: savedNikud,
  showPunct: savedPunct,
  fontScale: savedFontScale,
  fontFamily: savedPref("sm_font_family", ["sbl", "david", "frank"], "sbl"),
  density: savedPref("sm_density", ["compact", "standard", "spacious"], "standard"),
  inlineRt: savedBoolPref("sm_inline_rt", false),
  inlineTypos: savedBoolPref("sm_inline_typos", false),
  quietMarkup: savedBoolPref("sm_quiet_markup", false),
  focusMode: savedBoolPref("sm_focus_mode", false),
  isDrawerDocked: savedBoolPref("sm_drawer_docked", false),
  currentMaamarId: null,
  currentMaamar: null,
  currentSegIndex: null,
  currentSubSegIndex: null,
  highlightedKushyaId: null,
  kinyanRevealed: new Set(),
  openNoteSegs: new Set(),
  returnTrail: [],

  activeDrawerCit: null,
  activeDrawerAnchorIdx: null,
  activeDrawerFootnoteNum: null,
  activeDrawerAuditId: null,
  activeDrawerParallelId: null,
  activeDrawerParallel: null,
  activeDrawerSelfRefId: null,
  activeDrawerSelfRef: null,
  iyunStreamFilter: "all",
  iyunCourtFilter: "all",
  isProvenanceModalOpen: false,
  activeModalType: null, // null | "provenance" | "search" | "print" | "study" | "shortcuts" | "mistakes"
  studyHubTab: "bookmarks",
  mistakeModalTab: "report",
  mistakeFilterCategory: "all",
  mistakeDraft: null,
  mistakeConfirmClear: false,
  activePopoverMeta: null,

  topicSubtab: "concepts",
  topicQuery: "",
  sourceCorpusFilter: "all",
  sourceQuery: "",
  focusedThemeId: null,

  lastReaderRoute: null,
  lastTopicsRoute: null,
  lastSourcesRoute: null,
  lastThemesRoute: null,
};

let scrollSpyTimer = null;
let suppressScrollSpyUntil = 0;
let routeTransitionDepth = 0;
let searchNavTimer = null;

/* ==========================================================================
   HEBREW / ENGLISH UI DICTIONARIES & COMPLETE TAXONOMY MAPS
   ========================================================================== */

const UI_STRINGS = {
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
    trustSummary: (m, links) => `${m} מאמרים · ${links} קישורים מאומתים`,
    langSwitchTitle: "שפת תוויות הממשק: עברית / English (L)",
    nikudBtn: "ניקוד",
    nikudBtnTitle: "הצג / הסתר ניקוד במקור (N)",
    punctBtn: "פיסוק",
    punctBtnTitle: "הצג / הסתר פיסוק מודרני וחלוקת פסקאות (P)",
    subSegBadge: (segG, subIdx) => `אות ${segG} · ${subIdx}`,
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
    tocCountMaamarim: (n) => `${n} מאמרים`,
    tocYearPrefix: (yrHe) => `שנת ${yrHe}`,
    tocItemMeta: (mins, cits) => `${mins} דק׳ · ${cits} מקורות`,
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
    chapterSiblingBadge: (idx, total) => `מאמר ${intToGematria(idx)} מתוך ${intToGematria(total)} בפרק`,
    mavoTitle: "מבוא למאמר ומפת המהלך",
    mavoOpeningAnchor: (refUi) => `מקור הפתיחה: ${refUi} ↗`,
    kinyanVeilPrompt: "<strong>מצב קנין פעיל:</strong> קרא תחילה את לשון ה׳שם משמואל׳ בפנים ועיין במקורות, ונסה לעמוד בעצמך על הקושיות והיסוד.",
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
    subSegPermalinkTitle: (segG, subIdx) => `קישור ישיר לקטע ${segG} · ${subIdx}`,

    hearotHeading: "הערות ומראי מקומות",
    badgeUnconfirmed: "○ טקסט אינו זמין",
    badgeUnconfirmedTitle: "טקסט המקור המלא אינו זמין כעת בספריא או במאגרים העבריים הפתוחים",
    badgeVerifiedTitle: "מאומת מול לשון המקור",
    hearaUnavailableHint: "טקסט המקור המלא אינו זמין כעת במאגר — לחצו להקשר מלא, פרטי חיפוש ולינקים לבדיקה ידנית",
    girsaNotePrefix: "הערת נוסח:",
    identifiedSourcePrefix: "זיהוי המקור:",

    iyunimHeading: "עיונים והשוואות בספרי החסידות, המפרשים והלמדנות",
    guidingQuestionPrefix: "שאלת העיון:",
    oneLineNotePrefix: "תמצית ההקבלה:",
    drawerParTitle: (seferUi) => `עיין עוד והשוואה: ${seferUi}`,
    openSeferInSefaria: (seferUi) => `פתח את ה׳${seferUi}׳ בספריא ↗`,
    openExternalSource: "פתח במקור ↗",
    openInternalMaamar: "פתח מאמר זה בשם משמואל ←",
    blindReportBtn: (tot) => `✓ דו״ח משגיח עיוור (${tot}/10)`,
    relatedThemesHeading: "חבורות ונושאים משותפים בספר",
    prevMaamarPrefix: "→ המאמר הקודם:",
    nextMaamarPrefix: "המאמר הבא:",

    drawerAria: "עיין בפנים ופרטי אימות",
    closeAria: "סגור",
    drawerCitTitle: (refUi) => `עיין בפנים: ${refUi}`,
    drawerUnavailTitle: (refUi) => `מקור חסר טקסט מלא: ${refUi}`,
    unavailStepLabel: "תמצית הפסקה ב׳שם משמואל׳:",
    unavailBannerHeading: "טקסט המקור המלא אינו זמין כעת",
    unavailFallbackDetail: "המקור מובא בגוף מאמר 'שם משמואל', אך טקסט המקור המלא טרם נמצא במאגר ספריא המקומי או במאגרים העבריים הפתוחים המחוברים.",
    unavailContextLabel: (segN) => `ההקשר בשם משמואל (פסקה ${segN}):`,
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
    unavailLeadsToggle: (n) => `מועמדים חלקיים לבדיקה ידנית (${n} הצעות לא מאומתות)`,
    unavailLeadsDisclaimer: "אלו תוצאות קרובות שלא עברו את סף ההתאמה הדטרמיניסטי — יש לאמת ידנית לפני אימוץ.",
    unavailSearchLabel: "קישורי חיפוש ישירים לאיתור המקור:",
    unavailOtherAppearances: (n) => `מאמרים נוספים במהדורה זו המביאים מקור זה (${n}):`,
    methodDeterministic: "התאמה מדויקת אוטומטית",
    methodBlindAgent: "אומת ע״י סוכן עיוור",
    quoteInSmLabel: (segG) => `לשון הציטוט בשם משמואל (אות ${segG}):`,
    girsaBannerPrefix: "הערת נוסח ודיוק:",
    openFullChapterSefaria: "פתח את הפרק המלא בספריא ↗",
    openSourceOnProvider: (prov) => `פתח את המקור ב-${prov} ↗`,
    openInProvider: (prov) => `פתח ב-${prov} ↗`,
    otherAppearancesLabel: (n) => `מאמרים נוספים במהדורה זו המביאים מקור זה (${n}):`,
    auditReceiptHeader: (aid) => `קבלה מאת סוכן האימות חסר-ההקשר (${aid}):`,
    auditDetChecks: (pct) => `בדיקת קיום במאגר ספריא מקומי: ✓ | חפיפת תווים: ${pct}%`,
    auditDetChecksExternal: (prov, pct) => `בדיקת אימות מול מאגר ${prov}: ✓ | חפיפת תווים: ${pct}%`,
    auditDetChecksUnavailable: "בדיקת טקסט מלא במאגרים המחוברים: ✗ (טקסט המקור אינו זמין כעת)",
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
    auditIsolationBody: "סוכן האימות קיבל אך ורק את לשון ה׳שם משמואל׳ ואת הלשון המדויקת מספריא, ללא כותרת המאמר וללא טיוטת ההערה של העורך.",
    auditBlindSourceClaim: "חילוץ עיוור של סברת ה׳שם משמואל׳:",
    auditBlindTargetClaim: "חילוץ עיוור של סברת מקור ההשוואה:",
    auditScoreTitle: (tot) => `ניקוד המשגיח העיוור: ${tot}/10`,
    auditScoreBreakdown: (sa, cd, pv) => `ציר פסוק/מדרש משותף: ${sa}/2 · עומק סברתי: ${cd}/5 · תרומה לימודית: ${pv}/3`,

    topicsHeroTitle: "מפתח נושאים, מושגי החסידות ומפתח הקושיות",
    topicsHeroSub: "מיפוי שיטתי של יסודות המחשבה, לקסיקון מושגי סוכטשוב–קוצק–מהר״ל, ואינדקס השאלות והעיונים בפרשת וישב ובחנוכה",
    subtabConcepts: "מושגים ונושאים",
    subtabQuestions: "מפתח הקושיות והעיונים",
    subtabBridges: "גשר הלכה–חסידות (בית אבא)",
    subtabMeshalim: "מפתח המשלים",
    subtabLineage: "שלשלת המסירה",
    subtabMotifs: "קושיות ומקורות שבספרים",
    collectiveMotifsHeading: "מקורות קבוצתיים שבספרים ובמפרשים לאורך השנים",
    additionalWitnessesLabel: (n) => `מקורות נוספים בספרים (${n})`,
    motifCrossYearsLabel: (n) => `מופיע גם בשם משמואל (${n})`,
    collectiveBadgeLabel: (n) => `בספרים · ${n} מקורות`,
    witnessCountChip: (n) => `${n} מקורות`,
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
    sourcesHeroSub: "ערוך כסדר הקודש: תנ״ך, ש״ס בבלי, מדרשי חז״ל, זוהר וקבלה, מהר״ל וספרי החסידות — עם קישור ישיר לספריא ולכל מאמר המבאר את המקור",
    sourceSearchPlaceholder: "חפש פסוק, מסכת, דף, מדרש או ספר חסידות...",
    allSourcesPill: "כל המקורות",
    openInSefaria: "פתח בספריא ↗",
    noSourcesFound: "לא נמצאו מראי מקומות תואמים.",

    themesHeroTitle: "חבורות ונושאים משותפים בספר",
    themesHeroSub: "קבוצות מאמרים מפרשת וישב ומחנוכה הסובבים על ציר רעיוני אחד, מסודרים כמסלול לימוד מדורג מהנחת היסוד ועד ההתפתחות לאורך השנים",
    themeBadgeCount: (n) => `חבורה נושאית · ${n} מאמרים`,
    themeCoherenceBadge: (pct) => `✓ לכידות מאומתת (${pct}%)`,
    themeCoreQuestion: "שאלת היסוד המשותפת:",
    themeChronoEvolution: "התפתחות לאורך השנים:",
    themePathwayHeading: "מסלול לימוד מומלץ בחבורה:",
    themeStepLabel: (_stepNum, stepG, roleLbl) => `שלב ${stepG} · ${roleLbl}`,

    modalHeading: "על המהדורה ומנגנון האימות העיוור",
    modalSourceLicense: "מקור הטקסט והרישיון:",
    modalPrimarySourceVal: "ספר שם משמואל, דפוס ראשון פיוטרקוב תרפ״ז–תרצ״ד (דרך ספריית ספריא — נחלת הכלל)",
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

    // Reading Experience Enhancements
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
    searchLoadingCorpus: (done, total) => `טוען מאמרים לחיפוש (${done}/${total})...`,
    searchNoResults: "לא נמצאו תוצאות מתאימות.",
    searchResultCount: (n) => `נמצאו ${n} תוצאות`,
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
    cacheOfflineProgress: (d, t) => `מוריד מאמרים למטמון אופליין (${d}/${t})...`,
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
    mistakeCopyPromptBtn: (n) => `📋 העתק לפרומפט (${n})`,
    mistakeCopyJsonBtn: "{ } העתק JSON",
    mistakeExportJsonBtn: "⬇ הורד JSON",
    mistakeImportJsonBtn: "⬆ ייבוא JSON",
    mistakeClearAllBtn: "🗑 נקה הכל",
    mistakeClearConfirmPrompt: (n) => `למחוק את כל ${n} הדיווחים השמורים?`,
    mistakeClearConfirmBtn: "אשר מחיקה",
    mistakeFilterAll: "הכל",
    mistakeEditBtn: "ערוך",
    mistakeEmptyState:
      "אין עדיין שגיאות שמורות. ניתן לדווח מתוך כל קטע (🚩), בסימון טקסט, בחלונית מקור/עיון, בבועת ר״ת/ביאור מוצמדת או בקיצור R.",
    mistakeSavedToast: (n) => `הדיווח נשמר (סה״כ ${n})`,
    mistakeUpdatedToast: "הדיווח עודכן",
    mistakeDeletedToast: "הדיווח הוסר",
    mistakeClearedToast: "רשימת השגיאות נוקתה",
    mistakeCopiedPromptToast: (n) => `הועתקו ${n} דיווחים בפורמט פרומפט ללוח`,
    mistakeCopiedJsonToast: "הועתק JSON של הדיווחים ללוח",
    mistakeImportedToast: (n) => `יובאו ${n} דיווחים`,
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
    trustSummary: (m, links) => `${m} Discourses · ${links} Verified Links`,
    langSwitchTitle: "UI Labels Language: Hebrew / English (L)",
    nikudBtn: "Nikud",
    nikudBtnTitle: "Show / Hide Vowel Points (Nikud) in Source (N)",
    punctBtn: "Punctuation",
    punctBtnTitle: "Show / Hide Modern Punctuation & Paragraph Breaks (P)",
    subSegBadge: (_segG, subIdx, segN) => `Seg. ${segN}.${subIdx}`,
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
    tocCountMaamarim: (n) => `${n} ${n === 1 ? "discourse" : "discourses"}`,
    tocYearPrefix: (yrHe) => (yrHe ? `Year ${yrHe}` : "Year"),
    tocItemMeta: (mins, cits) => `${mins} min · ${cits} ${cits === 1 ? "source" : "sources"}`,
    tocDhPrefix: "Opening:",
    tocNoMatches: "No discourses match your search.",
    tocFutureParshiyos: "Ready for incoming discourses as additional volumes are added",

    studyModeAria: "Study mode",
    modeElucidated: "Study Edition",
    modeElucidatedTitle: "Vocalized source text paired with per-paragraph marginal guideposts and surgical term glosses",
    modePure: "Source Text Only",
    modePureTitle: "Clean sefer page with hover abbreviation & term-gloss popovers and on-demand marginal notes",
    modeKinyan: "Kinyan Mode (Active)",
    modeKinyanTitle: "Beit Midrash active study mode: progressively reveal questions, core principle, and marginal notes",
    printBtn: "🖨 Print Study Sheet",
    printBtnTitle: "Print this discourse with its sources as a study sheet",
    loadingCorpus: "Loading Shem MiShmuel corpus...",
    loadingMaamarPrefix: "Opening discourse:",
    loadError: (msg) => `Error loading dataset: ${msg}`,

    folioCenterTitle: "Shem MiShmuel",
    folioSecYear: (_secHe, _yrHe, secEn, yrNum) => `${secEn}${yrNum ? ` · ${yrNum}` : ""}`,
    chapterSiblingBadge: (idx, total) => `Discourse ${idx} of ${total} in Chapter`,
    mavoTitle: "Discourse Introduction & Route Map (Mavo)",
    mavoOpeningAnchor: (refUi) => `Opening Source: ${refUi} ↗`,
    kinyanVeilPrompt: "<strong>Kinyan Mode Active:</strong> Read the primary Shem MiShmuel text and Sefaria sources first, and try to identify the questions and core principle on your own.",
    kinyanRevealMavo: "Reveal Questions & Core Yesod",
    kushyaCardTitle: "Click to highlight the question and resolution segments in the text",
    kushyaJumpHint: (_fromG, _toG, fromN, toNums) => `Seg. ${fromN} → ${toNums}`,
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
    segPermalinkTitle: (_segG, segN) => `Direct link to Segment ${segN}`,
    subSegPermalinkTitle: (_segG, subIdx, segN) => `Direct link to Segment ${segN}.${subIdx}`,

    hearotHeading: "Citations & Marei Mekomos",
    badgeUnconfirmed: "○ Source Text Unavailable",
    badgeUnconfirmedTitle: "Full primary source text is not currently available in Sefaria or connected open Hebrew corpora",
    badgeVerifiedTitle: "Verified against primary source text",
    hearaUnavailableHint: "Primary source text not currently available — click for full discourse context, attribution details, and search links",
    girsaNotePrefix: "Textual Variant:",
    identifiedSourcePrefix: "Identified Source:",

    iyunimHeading: "Chassidic, Parshanut & Lomdus Parallels (Iyunim)",
    guidingQuestionPrefix: "Guiding Question:",
    oneLineNotePrefix: "Summary Note:",
    drawerParTitle: (seferUi) => `Parallel Comparison: ${seferUi}`,
    openSeferInSefaria: (seferUi) => `Open ${seferUi} on Sefaria ↗`,
    openExternalSource: "Open Source Text ↗",
    openInternalMaamar: "Open Discourse in Shem MiShmuel →",
    blindReportBtn: (tot) => `✓ Blind Verifier Audit (${tot}/10)`,
    relatedThemesHeading: "Related Thematic Pathways",
    prevMaamarPrefix: "← Previous:",
    nextMaamarPrefix: "Next:",

    drawerAria: "Primary source and verification details",
    closeAria: "Close",
    drawerCitTitle: (refUi) => `Primary Source: ${refUi}`,
    drawerUnavailTitle: (refUi) => `Source Text Unavailable: ${refUi}`,
    unavailStepLabel: "Discourse Segment Summary:",
    unavailBannerHeading: "Primary Source Text Not Currently Available",
    unavailFallbackDetail: "Cited inside this Shem MiShmuel discourse, but the full underlying source text was not found in Sefaria or connected open Hebrew corpora.",
    unavailContextLabel: (segN) => `Context in Shem MiShmuel (Segment ${segN}):`,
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
    unavailLeadsToggle: (n) => `Unverified Partial Leads for Manual Inspection (${n})`,
    unavailLeadsDisclaimer: "These partial textual leads did not meet deterministic verification thresholds — verify manually before adopting.",
    unavailSearchLabel: "Direct Search Links to Locate Source Text:",
    unavailOtherAppearances: (n) => `Other Discourses in This Edition Citing This Source (${n}):`,
    methodDeterministic: "Deterministic Exact Match",
    methodBlindAgent: "Verified by Blind Agent",
    quoteInSmLabel: (_segG, segN) => `Quoted in Shem MiShmuel (Segment ${segN}):`,
    girsaBannerPrefix: "Textual Variant & Diyuk Note:",
    openFullChapterSefaria: "Open Full Chapter on Sefaria ↗",
    openSourceOnProvider: (prov) => `Open Source on ${prov} ↗`,
    openInProvider: (prov) => `Open in ${prov} ↗`,
    otherAppearancesLabel: (n) => `Other Discourses Citing This Source (${n}):`,
    auditReceiptHeader: (aid) => `Context-Free Verifier Receipt (${aid}):`,
    auditDetChecks: (pct) => `Local Sefaria DB Check: ✓ | Character Overlap: ${pct}%`,
    auditDetChecksExternal: (prov, pct) => `${prov} Corpus Verification: ✓ | Character Overlap: ${pct}%`,
    auditDetChecksUnavailable: "Connected Open Corpora Check: ✗ (Full source text unavailable)",
    auditIndepSummary: "Independent Target Summary:",
    sourceLicensePrefix: "Source & License:",
    editionPrefix: "Edition:",
    licensePrefix: "License:",
    modalSourceLicensesHeading: "Source Corpus Licenses & Attribution:",
    modalSourceItemsCount: (n) => `${n.toLocaleString()} items`,
    selfRefDrawerTitle: (refUi) => `Author Self-Reference: ${refUi}`,
    selfRefTargetLabel: "Earlier Discourse Excerpt in Shem MiShmuel:",
    selfRefAnchorExcerptLabel: (_segG, segN) => `Back-Reference Cue (Segment ${segN}):`,
    selfRefSummaryLabel: "Target Discourse Summary:",
    selfRefTargetParagraphStepLabel: (_segG, segN) => `Relevant Paragraph (Segment ${segN}):`,
    selfRefOpenHere: "Open Earlier Discourse in Shem MiShmuel →",
    selfRefOpenParagraph: (_segG, segN) => `Go to Relevant Paragraph (Segment ${segN}) →`,
    selfRefOpenSefaria: "Open Earlier Discourse on Sefaria ↗",
    selfRefSameMaamarLabel: "Refers to an earlier passage in this discourse:",
    selfRefSharedSourcesLabel: "Shared Primary Sources:",

    drawerAuditTitle: "Context-Free Blind Verification Audit",
    auditVerifiedFallback: (aid) => `Audit record (${aid}) verified.`,
    auditIdLabel: "Audit ID:",
    auditIsolationTitle: "Strict Context Isolation:",
    auditIsolationBody: "The verifier received ONLY the raw Shem MiShmuel passage and the verbatim Sefaria target text — with zero access to the discourse title or the editor's draft footnote.",
    auditBlindSourceClaim: "Blind Extraction of Shem MiShmuel's Claim:",
    auditBlindTargetClaim: "Blind Extraction of Target Source's Claim:",
    auditScoreTitle: (tot) => `Blind Verifier Score: ${tot}/10`,
    auditScoreBreakdown: (sa, cd, pv) => `Shared Anchor: ${sa}/2 · Conceptual Depth: ${cd}/5 · Pedagogical Value: ${pv}/3`,

    topicsHeroTitle: "Topics, Chassidic Concepts & Index of Questions",
    topicsHeroSub: "Systematic index of Sochatchov–Kotzk–Maharal concepts, discourse questions, and Halacha-to-Chassidus bridges across Vayeshev & Chanukah",
    subtabConcepts: "Concepts & Topics",
    subtabQuestions: "Questions & Inquiries",
    subtabBridges: "Halacha–Chassidus Bridges",
    subtabMeshalim: "Parables (Meshalim)",
    subtabLineage: "Lineage Triads",
    subtabMotifs: "Collective Sources (Sefarim)",
    collectiveMotifsHeading: "Collective Classical Sources & Recurring Kushyos Across Years",
    additionalWitnessesLabel: (n) => `Additional Classical Sources (${n})`,
    motifCrossYearsLabel: (n) => `Also Discussed in Shem MiShmuel (${n})`,
    collectiveBadgeLabel: (n) => `Collective · ${n} sources`,
    witnessCountChip: (n) => `${n} sources`,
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
    sourcesHeroSub: "Ordered canonically across Tanach, Bavli, Midrash, Zohar, Rishonim, Maharal & Chassidus — with direct Sefaria links and every expounding discourse",
    sourceSearchPlaceholder: "Search verse, tractate, daf, Midrash, or Chassidic work...",
    allSourcesPill: "All Sources",
    openInSefaria: "Open on Sefaria ↗",
    noSourcesFound: "No matching source citations found.",

    themesHeroTitle: "Thematic Pathways Across the Sefer",
    themesHeroSub: "Curated multi-discourse constellations across Vayeshev and Chanukah revolving around a shared conceptual axis, arranged as progressive study pathways",
    themeBadgeCount: (n) => `Thematic Pathway · ${n} Discourses`,
    themeCoherenceBadge: (pct) => `✓ Verified Coherence (${pct}%)`,
    themeCoreQuestion: "Shared Core Question:",
    themeChronoEvolution: "Chronological Evolution:",
    themePathwayHeading: "Recommended Study Pathway:",
    themeStepLabel: (stepNum, _stepG, roleLbl) => `Step ${stepNum} · ${roleLbl}`,

    modalHeading: "Edition Provenance & Blind Verification",
    modalSourceLicense: "Primary Source & License:",
    modalPrimarySourceVal: "Sefer Shem MiShmuel, First Printing, Piotrków 1927–1934 (via Sefaria Open Library — Public Domain)",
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

    // Reading Experience Enhancements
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
    searchLoadingCorpus: (done, total) => `Loading discourses for search (${done}/${total})...`,
    searchNoResults: "No matching passages found.",
    searchResultCount: (n) => `Found ${n} matches`,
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
    cacheOfflineProgress: (d, t) => `Caching discourses for offline (${d}/${t})...`,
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
    mistakeCopyPromptBtn: (n) => `📋 Copy for AI (${n})`,
    mistakeCopyJsonBtn: "{ } Copy JSON",
    mistakeExportJsonBtn: "⬇ Export JSON",
    mistakeImportJsonBtn: "⬆ Import JSON",
    mistakeClearAllBtn: "🗑 Clear All",
    mistakeClearConfirmPrompt: (n) => `Delete all ${n} saved reports?`,
    mistakeClearConfirmBtn: "Confirm Clear",
    mistakeFilterAll: "All",
    mistakeEditBtn: "Edit",
    mistakeEmptyState:
      "No mistakes collected yet. Report from any segment (🚩), text selection, source/parallel drawer, pinned tooltip, or press R.",
    mistakeSavedToast: (n) => `Mistake saved (${n} total)`,
    mistakeUpdatedToast: "Mistake updated",
    mistakeDeletedToast: "Mistake removed",
    mistakeClearedToast: "Mistake collection cleared",
    mistakeCopiedPromptToast: (n) => `Copied ${n} reports for AI to clipboard`,
    mistakeCopiedJsonToast: "Copied mistakes JSON to clipboard",
    mistakeImportedToast: (n) => `Imported ${n} reports`,
    mistakeCopyErrorToast: "Unable to copy to clipboard",
  },
};

const ROLE_LABELS = {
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

const REL_LABELS = {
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

const STREAM_LABELS_HE = {
  sochatchov_avnei_nezer: "בית אבא – אבני נזר / סוכטשוב",
  kotzk_gur_peshischa: "בית קוצק, פשיסחא וגור",
  izhbitz_radzin_lublin: "איזביצה, ראדזין ולובלין",
  classic_chassidus: "חסידות קלאסית וחב\"ד",
  maharal: "תורת המהר\"ל מפראג",
  kabbalah_rishonim: "קבלה, ראשונים ומחשבה",
  parshanut_aggadah: "פרשנות המקרא ואגדתא",
  lomdus_halacha: "למדנות והלכה",
  mussar_machshavah: "מוסר ומחשבה",
  intra_shem_mishmuel: "שם משמואל במקומות אחרים",
};

const STREAM_LABELS_EN = {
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

const COURT_LABELS_HE = {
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

const COURT_LABELS_EN = {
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

const ERA_LABELS_EN = {
  pre_wwi_sochatchov: "Pre-WWI Sochatchov (1910–1914)",
  wwi_refugee_lodz: "WWI Exile in Łódź (1914–1918)",
  wwi_lodz_warsaw: "WWI Exile in Łódź (1914–1918)",
  post_wwi_poland_otwock: "Post-WWI Poland & Otwock (1919–1926)",
  post_wwi_poland: "Post-WWI Poland & Otwock (1919–1926)",
};

const HISTORICAL_NOTES_EN = {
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

// Complete 68-section English map for arbitrary Shem MiShmuel ranges
const SECTION_LABELS_EN = {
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

const SEFER_LABELS_EN = {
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

const AUTHOR_LABELS_EN = {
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
  'הנצי"ב מוולוז\'ין': "Netziv of Volozhin (R' Naftali Tzvi Yehudah Berlin)",
  "רבי פנחס הלוי הורוויץ (בעל ההפלאה)": "Baal HaFla'ah (R' Pinchas HaLevi Horowitz)",
  "רבי יצחק עראמה": "R' Yitzchak Arama",
  "רבנו בחיי אבן פקודה": "Rabbeinu Bahya ibn Pakuda",
  "רבי יוסף אלבו": "R' Yosef Albo",
  "רבי יהודה הלוי": "R' Yehudah HaLevi",
  'רבנו נסים בן ראובן (הר"ן)': "Ran (Rabbeinu Nissim of Girona)",
  'רבי משה חיים לוצאטו (הרמח"ל)': "Ramchal (R' Moshe Chaim Luzzatto)",
  "רבי חיים מוולוז'ין": "R' Chaim of Volozhin",
};

const EXTERNAL_REF_LABELS_EN = {
  'ספר מצוות גדול (סמ"ג)': "Sefer Mitzvot Gadol (Semag)",
  "אבני נזר (מסורת בית אבא)": "Avnei Nezer (Sochatchov Tradition)",
  "אגלי טל (רבי אברהם בורנשטיין מסוכטשוב)": "Eglei Tal (R' Avraham Bornsztain)",
  "פנים יפות (רבי פנחס הלוי הורוויץ)": "Panim Yafot (R' Pinchas Horowitz)",
  "רות רבה": "Ruth Rabbah",
  "ספר אבודרהם": "Sefer Abudraham",
  'ליקוטי תורה להאריז"ל': "Likkutei Torah (Arizal)",
  "פני יהושע על שבת כ״א ע״ב": "Pnei Yehoshua on Shabbat 21b",
  'שלחן ערוך האר"י (הלכות תפילין)': "Shulchan Arukh HaAri (Laws of Tefillin)",
  'אבני נזר': "Avnei Nezer",
  'אבני נזר (הגדה של פסח)': "Avnei Nezer (Passover Haggadah)",
  'אבני נזר על התורה': "Avnei Nezer on the Torah",
  'אדמו"ר מקוצק': "Kotzker Rebbe (R' Menachem Mendel of Kotzk)",
  'אוצר מדרשים, חנוכה': "Otzar Midrashim, Chanukah",
  'אור תורה למגיד ממעזריטש': "Ohr Torah (Maggid of Mezeritch)",
  'ב"ח, אורח חיים תר״ע': "Bach, Orach Chaim 670",
  'בוצינא דנהורא': "Butzina DiNehora (R' Baruch of Medzhybizh)",
  'בעל הטורים על בראשית ל״ז:כ״ג:א׳': "Baal HaTurim on Genesis 37:23:1",
  'בעל שם טוב': "Baal Shem Tov",
  'ברכת את צמח דוד (תפילת שמונה עשרה)': "Et Tzemach David Blessing (Amidah)",
  'ברכת המזון (נוסח אשכנז)': "Grace After Meals (Birkat HaMazon, Ashkenaz)",
  'ברכת מודים (תפילת שמונה עשרה)': "Modim Blessing (Amidah)",
  'דברי חז"ל': "Words of the Sages (Chazal)",
  'דרישה, יורה דעה רס״ה': "Derishah, Yoreh Deah 265",
  'הגדה של פסח (אנוס על פי הדיבור)': "Passover Haggadah (Compelled by Divine Decree)",
  'החוזה מלובלין': "The Seer of Lublin (R' Yaakov Yitzchak Horowitz)",
  'המגיד ממעזריטש': "The Maggid of Mezeritch (R' Dov Ber)",
  'השגות הרמב"ן על ספר המצוות, שורש א׳': "Ramban's Hasagot on Sefer HaMitzvot, Principle 1",
  'זוהר הקדוש': "Zohar HaKadosh",
  'זוהר הקדוש ח״א דף ב׳ ע״ב': "Zohar HaKadosh, Vol. 1, 2b",
  'זוהר הקדוש ח״א דף נ״ט ע״ב': "Zohar HaKadosh, Vol. 1, 59b",
  'זוהר הקדוש ח״א דף קכ״ב ע״א': "Zohar HaKadosh, Vol. 1, 122a",
  'זוהר הקדוש ח״א דף קל״ז ע״ב': "Zohar HaKadosh, Vol. 1, 137b",
  'זוהר הקדוש ח״א דף קע״א ע״ב': "Zohar HaKadosh, Vol. 1, 171b",
  'זוהר הקדוש ח״א דף קע״ד ע״ב': "Zohar HaKadosh, Vol. 1, 174b",
  'זוהר הקדוש ח״א דף ק״פ ע״א': "Zohar HaKadosh, Vol. 1, 180a",
  'זוהר הקדוש ח״א דף רל״ה ע״ב': "Zohar HaKadosh, Vol. 1, 235b",
  'זוהר הקדוש ח״ב דף ל״ד ע״א': "Zohar HaKadosh, Vol. 2, 34a",
  'זוהר הקדוש ח״ב דף פ״ה ע״א': "Zohar HaKadosh, Vol. 2, 85a",
  'זוהר הקדוש ח״ג דף מ״ו ע״ב': "Zohar HaKadosh, Vol. 3, 46b",
  'זוהר הקדוש ח״ג דף צ״ה ע״א': "Zohar HaKadosh, Vol. 3, 95a",
  'זוהר הקדוש, וירא י״ב:א׳': "Zohar HaKadosh, Vayera 12:1",
  'זוהר הקדוש, וירא י״ב:ב׳': "Zohar HaKadosh, Vayera 12:2",
  'זוהר הקדוש, וישלח ג׳:א׳': "Zohar HaKadosh, Vayishlach 3:1",
  'זוהר הקדוש, ויקהל ל״ד:שצ״ז': "Zohar HaKadosh, Vayakhel 34:397",
  'זוהר הקדוש, שלח לך': "Zohar HaKadosh, Shelach Lekha",
  'זוהר חדש, פרשת וישב א׳': "Zohar Chadash, Vayeshev 1",
  'זמירות שבת': "Shabbos Zemirot",
  'חובות הלבבות, שער יחוד המעשה ה׳': "Chovot HaLevavot, Gate of Unity of Action 5",
  'חידושי אגדות על נדה ל׳ ע״ב': "Chiddushei Aggadot (Maharal) on Niddah 30b",
  'חידושי אגדות על שבת כ״ג ע״ב': "Chiddushei Aggadot (Maharsha) on Shabbat 23b",
  'חידושי אגדות על שבת ל״ג ע״ב': "Chiddushei Aggadot (Maharal) on Shabbat 33b",
  'חידושי אגדות, שבת כ״א ע״ב': "Chiddushei Aggadot (Maharal) on Shabbat 21b",
  'חידושי הר"ן על שבת כ״ב ע״ב': "Chiddushei HaRan on Shabbat 22b",
  'חידושי הרי"ם': "Chiddushei HaRim",
  'חידושי הרי"ם על התורה, וארא': "Chiddushei HaRim on the Torah, Vaera",
  'חידושי הרשב"א על תענית ט״ו ע״א': "Chiddushei HaRashba on Taanit 15a",
  'טעמי המצות להרדב"ז': "Ta'amei HaMitzvot (Radbaz)",
  'יומא כ״ח ע״ב': "Yoma 28b",
  'כוונת המקוה להאר"י': "Kavanat HaMikveh (Arizal)",
  'כתבי האריז"ל': "Writings of the Arizal (Kitvei HaAri)",
  'כתובות ג׳ ע״ב': "Ketubot 3b",
  'מאמר חקור דין': "Maamar Chikur Din (Rama MiPano)",
  'מאמר קדמונים (שאלת חכם חצי תשובה)': "Proverb of the Sages (Asking Wisely Is Half the Answer)",
  'מגלה עמוקות, וישב': "Megalleh Amukkot, Vayeshev",
  'מדרש משלי א׳:כ׳': "Midrash Mishlei 1:20",
  'מדרש תנחומא, האזינו ח׳': "Midrash Tanchuma, Haazinu 8",
  'מהר"י וייל קכ״ה': "Responsa Mahari Weil 125",
  'מהר"ל מפראג': "Maharal of Prague",
  'מחזור ראש השנה': "Rosh Hashanah Machzor",
  'מכילתא דרבי ישמעאל ט״ו:א׳': "Mekhilta DeRabbi Yishmael 15:1",
  'מכילתא דרבי ישמעאל כ׳:ב׳': "Mekhilta DeRabbi Yishmael 20:2",
  'מכילתא דרבי ישמעאל, מסכתא דבחדש ז׳': "Mekhilta DeRabbi Yishmael, Tractate BaChodesh 7",
  'מכילתא דרבי ישמעאל, מסכתא דפסחא ט׳': "Mekhilta DeRabbi Yishmael, Tractate Pisha 9",
  'מלחמת השם על שבת ט׳ ע״ב': "Milchemet Hashem (Ramban) on Shabbat 9b (Rif)",
  'מצודת דוד להרדב"ז': "Metzudat David (Radbaz)",
  'נוסח הנרות הללו': "HaNerot Halalu Liturgy",
  'סידור האר"י': "Siddur HaAri",
  'סידורים': "Traditional Prayerbooks (Siddurim)",
  'ספר המדות לאריסטו': "Nicomachean Ethics (Aristotle)",
  'ספר העיטור': "Sefer HaIttur",
  'ספר חקור דין': "Sefer Chikur Din (Rama MiPano)",
  'ספר יוסיפון': "Sefer Yosippon",
  'ספר מצוות גדול (סמ"ג), הלכות חנוכה': "Sefer Mitzvot Gadol (Semag), Laws of Chanukah",
  'ספרא, בחוקותי ח׳:ז׳': "Sifra, Bechukotai 8:7",
  'ספרי חסידות (דורשי רשומות)': "Chassidic Works (Dorshei Reshumot)",
  'ספרי קבלה': "Kabbalistic Works",
  'ספרי קבלה וחסידות': "Kabbalistic & Chassidic Works",
  'עבודת ישראל': "Avodat Yisrael (Maggid of Kozhnitz)",
  'עשרה מאמרות': "Asarah Maamarot (Rama MiPano)",
  'פיוט יום ליבשה (רבי יהודה הלוי)': "Piyyut Yom LeYabasha (R' Yehuda HaLevi)",
  'פיוט לכה דודי': "Lekha Dodi (Kabbalat Shabbat Piyyut)",
  'פיוט מוסף לשבת שקלים': "Piyyut for Musaf, Shabbat Shekalim",
  'פיוט מעוז צור': "Maoz Tzur Piyyut",
  'פירוש הרמ"ז': "Commentary of the Ramaz (R' Moshe Zacuto)",
  'פירוש הרמ"ז על הזוהר': "Ramaz Commentary on the Zohar",
  'פירוש הרמב"ן על שיר השירים': "Ramban Commentary on Song of Songs",
  'פירוש רש"י על בראשית רבה': "Commentary on Bereishit Rabbah (Attributed to Rashi)",
  'פנים יפות': "Panim Yafot (R' Pinchas Horowitz)",
  'פסיקתא רבתי כ״ב:ו׳': "Pesikta Rabbati 22:6",
  'פרי עץ חיים': "Peri Etz Chaim",
  'פרי עץ חיים, שער ראש חודש': "Peri Etz Chaim, Gate of Rosh Chodesh",
  'קול שמחה': "Kol Simchah (R' Simchah Bunim of Peshischa)",
  'ריטב"א על שבת כ״א ע״ב': "Ritva on Shabbat 21b",
  'רמב"ם, הלכות חובל ומזיק ז׳:ז׳': "Mishneh Torah, Wounding and Damaging 7:7",
  'רמב"ם, הלכות תמורה ד׳:י״ג': "Mishneh Torah, Substituted Offerings 4:13",
  'רמב"ן על במדבר ל״א:י״ז': "Ramban on Numbers 31:17",
  'רמב"ן על בראשית א׳:ב׳': "Ramban on Genesis 1:2",
  'שאגת אריה נ״ג': "Responsa Sha'agat Aryeh 53",
  'שו"ת הרשב"א ח"ד קפ״ז': "Responsa HaRashba, Part IV, 187",
  'שער הכוונות, דרושי חנוכה': "Sha'ar HaKavanot, Chanukah Discourses",
  'שער הכוונות, דרושי ראש חודש': "Sha'ar HaKavanot, Rosh Chodesh Discourses",
  'שער הפסוקים, וישב': "Sha'ar HaPesukim, Vayeshev",
  'שער הפסוקים, פרשת שמיני': "Sha'ar HaPesukim, Shemini",
  'שער הפסוקים, שמות': "Sha'ar HaPesukim, Shemot",
  'שערי אורה, שער א׳': "Sha'arei Orah, Gate 1",
  'תוספות על שבת כ״א ע״ב:א׳:א׳': "Tosafot on Shabbat 21b:1:1",
  'תוספות על שבת כ״ב ע״א:ג׳': "Tosafot on Shabbat 22a:3",
  'תעלומות חכמה על קהלת ט׳:א׳': "Taalumot Chokhmah on Ecclesiastes 9:1",
  'תפילת הלל': "Hallel Liturgy",
  'תפילת מוסף למועדים': "Festival Musaf Liturgy",
  'תפילת מוסף לשבת': "Shabbos Musaf Liturgy",
  'תפילת על הנסים': "Al HaNissim Prayer",
  'תפילת תחנון': "Tachanun Liturgy",
};

const OCCASION_BUCKET_LABELS_EN = {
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

const CORPUS_LABELS_EN = {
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

const FACET_LABELS_EN = {
  yosf_and_shvatim: "Yosef, Yaakov & the Tribes",
  ner_chanukah_and_yavan: "Chanukah, Menorah & Greece",
  shabbos_and_zmanim: "Shabbos, Rosh Chodesh & Moadim",
  halacha_and_lomdus: "Halacha & Lomdus in Chassidus",
  avodas_hashem_and_nefesh: "Avodas Hashem & Inner Life",
  metaphysics_and_briah: "Creation & Divine Governance",
};

const PATHWAY_ROLE_LABELS_EN = {
  foundational_yesod: "Foundational Principle",
  deepening_mechanism: "Deepening the Mechanism",
  dialectical_tension: "Dialectical Expansion",
  moed_application: "Festival Synthesis",
  avodah_culmination: "Practical Culmination",
};

const APPEARANCE_ROLE_EN = {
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

/* ==========================================================================
   DIRECTION & UI FORMATTING HELPERS
   ========================================================================== */

function t() {
  return UI_STRINGS[state.uiLang] || UI_STRINGS.he;
}

function isEn() {
  return state.uiLang === "en";
}

function uiDir() {
  return state.uiLang === "en" ? "ltr" : "rtl";
}

function uiDirAttr() {
  return `dir="${uiDir()}"`;
}

function sectionTitleUi(secId, fallbackHe) {
  return isEn() ? SECTION_LABELS_EN[secId] || fallbackHe : fallbackHe;
}

function eraLabelUi(eraCode, fallbackHe) {
  return isEn() ? ERA_LABELS_EN[eraCode] || fallbackHe : fallbackHe;
}

function seferTitleUi(seferHe) {
  return seferHe;
}

function authorNameUi(authorHe) {
  return isEn() ? AUTHOR_LABELS_EN[authorHe] || authorHe : authorHe;
}

const PROVIDER_LABELS = {
  sefaria: { he: "ספריא", en: "Sefaria" },
  wikisource_he: { he: "ויקיטקסט העברי", en: "Hebrew Wikisource" },
  jewishbooks: { he: "אוצר הספרים היהודי", en: "JewishBooks Wiki" },
  dicta_library: { he: "ספריית דיקטה", en: "Dicta Library" },
  otzaria: { he: "אוצריא", en: "Otzaria" },
  alhatorah: { he: "על התורה", en: "AlHaTorah" },
  hebrewbooks: { he: "היברובוקס", en: "HebrewBooks" },
  chabadlibrary: { he: "ספריית חב\"ד", en: "ChabadLibrary" },
  daat: { he: "אתר דעת", en: "Daat Library" },
  benyehuda: { he: "פרויקט בן-יהודה", en: "Project Ben-Yehuda" },
  opensiddur: { he: "סידור פתוח", en: "Open Siddur" },
  tashma: { he: "תא שמע", en: "Tashma Library" },
  curated_print: { he: "מהדורה מודפסת", en: "Curated Print" },
  unavailable: { he: "לא זמין", en: "Unavailable" },
};

const CATEGORY_LABELS = {
  tanach: { he: "תנ\"ך", en: "Tanach" },
  bavli: { he: "תלמוד בבלי", en: "Talmud Bavli" },
  yerushalmi: { he: "תלמוד ירושלמי", en: "Talmud Yerushalmi" },
  mishnah_tosefta: { he: "משנה ותוספתא", en: "Mishnah & Tosefta" },
  midrash_aggadah: { he: "מדרש ואגדה", en: "Midrash Aggadah" },
  midrash_halacha: { he: "מדרש הלכה", en: "Midrash Halacha" },
  zohar_kabbalah: { he: "זוהר וקבלה", en: "Zohar & Kabbalah" },
  rishonim: { he: "ראשונים", en: "Rishonim" },
  maharal: { he: "ספרי מהר\"ל", en: "Maharal" },
  acharonim_chassidus: { he: "אחרונים וחסידות", en: "Acharonim & Chassidus" },
};

const CITATION_MODE_LABELS = {
  direct_quote: { he: "ציטוט מפורש", en: "Direct Quote" },
  paraphrase: { he: "פרפרזה / תוכן הדברים", en: "Paraphrase" },
  explicit_locus: { he: "ציון מקום מפורש", en: "Explicit Locus" },
  implicit_allusion: { he: "רמז ענייני", en: "Implicit Allusion" },
  composite_quote: { he: "ציטוט משולב", en: "Composite Quote" },
};

const USAGE_ROLE_LABELS = {
  opening_catalyst: { he: "פתיחת המאמר והיסוד", en: "Opening Catalyst" },
  kushya_target: { he: "יסוד לקושיה", en: "Kushya Target" },
  diyuk_wording: { he: "דיוק בלשון", en: "Verbal Diyuk" },
  proof_text: { he: "ראיה למהלך", en: "Proof Text" },
  resolved_contradiction: { he: "יישוב סתירה", en: "Resolved Contradiction" },
  supporting_illustration: { he: "סיוע והמחשה", en: "Supporting Illustration" },
};

const PROVIDER_CHECK_STATUS_LABELS = {
  not_found: { he: "לא נמצא במאגר", en: "Not Found" },
  no_confident_match: { he: "ללא התאמה מובהקת", en: "No Confident Match" },
  skipped_offline: { he: "לא נבדק ברשת", en: "Skipped (Offline)" },
  error: { he: "שגיאת חיבור", en: "Fetch Error" },
};

function providerLabelUi(provider) {
  const row = PROVIDER_LABELS[provider];
  if (!row) return provider || "";
  return isEn() ? row.en : row.he;
}

function enumLabelUi(map, key) {
  const row = map?.[key];
  if (!row) return key || "";
  return isEn() ? row.en : row.he;
}

/**
 * Translates Hebrew liturgical/year occasion labels (e.g. `שנת תרע"ב. מוצש"ק ליל ב'`,
 * `יום א' דר"ח טבת`, `זאת חנוכה בסעודה`, `שלישי למילה`) into crisp English UI labels
 * while keeping Hebrew year names when `yearHe` is provided.
 */
function formatOccasionUi(labelHe, yearNum, yearHe = "") {
  return formatOccasionLabel(labelHe, yearNum, yearHe, state.uiLang);
}

function yearDisplayUi(yrHe, yrNum) {
  return isEn() ? (yrNum ? String(yrNum) : yrHe) : yrHe;
}

const DATA_MODULES = import.meta.glob("/data/**/*.json", { import: "default" });

async function loadData(relPath) {
  const key = `/${String(relPath).replace(/^\/+/, "")}`;
  const loader = DATA_MODULES[key];
  if (!loader) throw new Error(`Unknown data module: ${relPath}`);
  return loader();
}

function stripNikudStr(str) {
  return stripDiacriticsOnly(str);
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toast-banner");
  if (!el) return;
  el.textContent = msg;
  el.setAttribute("dir", uiDir());
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2300);
}

function applyDisplayPrefs() {
  const root = document.documentElement;
  root.setAttribute("data-font", state.fontFamily);
  root.setAttribute("data-density", state.density);
  if (state.inlineRt) root.setAttribute("data-inline-rt", "true");
  else root.removeAttribute("data-inline-rt");
  if (state.inlineTypos) root.setAttribute("data-inline-typos", "true");
  else root.removeAttribute("data-inline-typos");
  if (state.quietMarkup) root.setAttribute("data-quiet-markup", "true");
  else root.removeAttribute("data-quiet-markup");
  if (state.focusMode) root.setAttribute("data-focus-mode", "true");
  else root.removeAttribute("data-focus-mode");

  const focusBtn = document.getElementById("btn-focus-mode");
  if (focusBtn) {
    focusBtn.classList.toggle("active", state.focusMode);
    focusBtn.setAttribute("aria-pressed", String(state.focusMode));
  }
  const ws = document.getElementById("workspace");
  if (ws) ws.setAttribute("data-focus", String(state.focusMode));
}

async function ensureAuditsForSection(sectionId) {
  await state.auditsReady;
  if (!sectionId || !state.auditShardIndex) return;
  const secKey = String(sectionId).trim();
  if (!secKey || state.auditShardsLoaded.has(secKey)) return;
  if (state.auditShardPromises.has(secKey)) {
    return state.auditShardPromises.get(secKey);
  }
  const shardsMap = state.auditShardIndex.shards || {};
  if (Object.keys(shardsMap).length > 0 && !(secKey in shardsMap)) {
    state.auditShardsLoaded.add(secKey);
    return;
  }
  const pattern = state.manifest?.entrypoints?.audits_shard_pattern || "data/audits/{section_id}.json";
  const relPath = pattern.replace("{section_id}", secKey);
  const p = loadData(relPath)
    .then((audDoc) => {
      for (const a of audDoc?.audits || []) {
        state.auditsById[a.audit_id] = a;
      }
      state.auditShardsLoaded.add(secKey);
    })
    .catch(() => {
      state.auditShardsLoaded.add(secKey);
    });
  state.auditShardPromises.set(secKey, p);
  return p;
}

async function ensureAuditLoaded(auditId, sectionHint = null) {
  await state.auditsReady;
  if (auditId && state.auditsById[auditId]) return state.auditsById[auditId];
  const sec = sectionHint || inferAuditSectionFromId(auditId);
  if (sec) {
    await ensureAuditsForSection(sec);
    if (auditId && state.auditsById[auditId]) return state.auditsById[auditId];
  }
  const files = state.auditShardIndex?.files || [];
  for (const rel of files) {
    const fname = rel.split("/").pop() || "";
    const secKey = fname.replace(/\.json$/i, "");
    if (!secKey || state.auditShardsLoaded.has(secKey)) continue;
    await ensureAuditsForSection(secKey);
    if (auditId && state.auditsById[auditId]) return state.auditsById[auditId];
  }
  return auditId ? state.auditsById[auditId] : null;
}

function toggleFocusMode() {
  state.focusMode = !state.focusMode;
  try {
    localStorage.setItem("sm_focus_mode", String(state.focusMode));
  } catch {
    // ignore
  }
  applyDisplayPrefs();
}

function updateReadingProgress() {
  const fill = document.getElementById("reading-progress-fill");
  const sheet = document.getElementById("sefer-sheet");
  if (!fill || !sheet || state.activeView !== "reader") return;
  const rect = sheet.getBoundingClientRect();
  const total = Math.max(1, sheet.offsetHeight - window.innerHeight * 0.55);
  const scrolled = Math.max(0, -rect.top + 80);
  const pct = Math.min(100, Math.max(0, Math.round((scrolled / total) * 100)));
  fill.style.width = `${pct}%`;
}

function renderMiniOutline() {
  const el = document.getElementById("maamar-mini-outline");
  const m = state.currentMaamar;
  if (!el) return;
  if (!m || state.activeView !== "reader") {
    el.classList.add("hidden");
    return;
  }
  el.classList.remove("hidden");
  const dict = t();
  const dirAttr = uiDirAttr();
  const bodySegs = (m.segments || []).filter((s) => !(s.discourse_role === "year_header" && s.source_raw.length < 40));
  const activeSeg = bodySegs.find((s) => s.seg_index === state.currentSegIndex) || bodySegs[0];
  const activeStep = activeSeg?.step_he ? activeSeg.step_he : "";
  const learned = isMaamarLearned(m.maamar_id);

  const pillsHtml = [
    `<button type="button" class="mini-pill" data-jump-target=".mavo-box">${isEn() ? "Mavo" : "מבוא"}</button>`,
    ...bodySegs.slice(0, 12).map((s) => {
      const lbl = isEn() ? String(s.seg_index) : intToGematria(s.seg_index);
      const isAct = s.seg_index === state.currentSegIndex ? " active" : "";
      return `<button type="button" class="mini-pill${isAct}" data-jump-seg="${s.seg_index}">${esc(lbl)}</button>`;
    }),
    `<button type="button" class="mini-pill" data-jump-target=".hearot-section">${isEn() ? "Sources" : "הערות"}</button>`,
    (m.parallels || []).some((p) => (p.tier || "iyun") === "iyun")
      ? `<button type="button" class="mini-pill" data-jump-target=".iyunim-box">${isEn() ? "Iyunim" : "עיונים"}</button>`
      : "",
  ]
    .filter(Boolean)
    .join("");

  el.innerHTML = `
    <div class="mini-outline-pills" ${dirAttr}>${pillsHtml}</div>
    ${activeStep ? `<div class="mini-outline-step" dir="rtl" title="${esc(activeStep)}">${esc(activeStep)}</div>` : ""}
    <div class="mini-outline-actions" ${dirAttr}>
      <button type="button" id="btn-toggle-learned" class="learned-toggle-btn${learned ? " is-learned" : ""}" aria-pressed="${learned}">
        ${esc(learned ? dict.learnedBadge : dict.markLearned)}
      </button>
    </div>
  `;
}

function syncDrawerDockLayout() {
  const ws = document.getElementById("workspace");
  const drawer = document.getElementById("source-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  const dockBtn = document.getElementById("btn-drawer-dock");
  const isOpen = drawer && !drawer.classList.contains("hidden");
  const canDock = window.innerWidth >= 1280 && state.activeView === "reader";
  const docked = Boolean(isOpen && state.isDrawerDocked && canDock);

  if (ws) ws.classList.toggle("drawer-docked", docked);
  if (dockBtn) {
    dockBtn.classList.toggle("active", state.isDrawerDocked);
    dockBtn.setAttribute("aria-pressed", String(state.isDrawerDocked));
  }
  if (backdrop && isOpen) {
    backdrop.classList.toggle("hidden", docked);
  }
  syncBodyScrollLock();
}

function stepCitationInDrawer(delta) {
  const m = state.currentMaamar;
  if (!m) return;
  const numbered = getNumberedCitations(m);
  if (!numbered.length) return;
  let idx = numbered.findIndex((c) => c._num === state.activeDrawerFootnoteNum);
  if (idx < 0) idx = delta > 0 ? 0 : numbered.length - 1;
  else idx = (idx + delta + numbered.length) % numbered.length;
  const target = numbered[idx];
  if (!target) return;
  router.navigate(
    getCurrentStateRoute({
      maamarId: m.maamar_id,
      seg: target.seg_index,
      sub: findSubSegForCitation(m, target),
      footnote: String(target._num),
      anchor: null,
      audit: null,
      parallel: null,
      selfref: null,
    }),
    { info: { preserveFocus: true } }
  );
}

const MOBILE_BREAKPOINT = 980;

function applyTheme(theme, persist = false) {
  const normalized = theme === "dark" || theme === "sepia" ? theme : "light";
  document.documentElement.setAttribute("data-theme", normalized);
  const metaTheme = document.getElementById("meta-theme-color");
  if (metaTheme) {
    metaTheme.setAttribute("content", THEME_COLORS[normalized] || THEME_COLORS.light);
  }
  const dict = t();
  const iconEl = document.getElementById("theme-toggle-icon");
  const labelEl = document.getElementById("theme-toggle-label");
  if (iconEl) {
    iconEl.textContent = normalized === "dark" ? "☀" : normalized === "sepia" ? "◐" : "☾";
  }
  if (labelEl) {
    labelEl.textContent =
      normalized === "dark" ? dict.themeLightShort : normalized === "sepia" ? dict.themeSepiaShort : dict.themeDarkShort;
    labelEl.setAttribute("dir", uiDir());
  }
  if (!iconEl && !labelEl) {
    const btn = document.getElementById("btn-theme-toggle");
    if (btn) btn.textContent = normalized === "dark" ? "☀" : normalized === "sepia" ? "◐" : "☾";
  }
  if (persist) {
    try {
      localStorage.setItem("sm_theme", normalized);
    } catch {
      // ignore storage errors
    }
  }
}

let activePopoverTrigger = null;
let activePopoverKey = null;
let activePopoverPinned = false;
let activePopoverScrollY = null;
let activeRtId = null;
let activeGlossId = null;
let activeTypoId = null;
let glossPulseTimer = null;
let glossPulseId = null;

function cssEscapeId(id) {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(id);
  }
  return String(id).replace(/["\\]/g, "\\$&");
}

function getInlineAnnotationTarget(el) {
  if (!el || typeof el.closest !== "function") return null;
  const typoEl = el.closest(".text-typo");
  const rtEl = el.closest(".rt-abbr");
  const glossEl = el.closest(".term-gloss");
  if (!typoEl && !rtEl && !glossEl) return null;

  const typoId = typoEl?.dataset.typoId || null;
  const typoOrig = typoEl?.dataset.typoOrig || "";
  const typoSugg = typoEl?.dataset.typoSugg || "";
  const typoNote = typoEl?.dataset.typoNote || "";
  const rtId = rtEl?.dataset.rtId || null;
  const rtText = rtEl?.dataset.expanded || "";
  const glossId = glossEl?.dataset.glossId || null;
  const glossPhrase = glossEl?.dataset.glossPhrase || "";
  const glossText = glossEl?.dataset.gloss || "";
  if (!typoSugg && !rtText && !glossText) return null;

  return {
    typoEl,
    rtEl,
    glossEl,
    anchorEl: typoEl || rtEl || glossEl,
    typoId,
    typoOrig,
    typoSugg,
    typoNote,
    rtId,
    rtText,
    glossId,
    glossPhrase,
    glossText,
    key: `${typoId || ""}|${rtId || ""}|${glossId || ""}`,
  };
}

function setGroupHighlight(rtId, glossId, typoId, { active = false, hover = false } = {}) {
  const sheet = document.getElementById("sefer-sheet");
  if (!sheet) return;
  if (typoId) {
    sheet.querySelectorAll(`.text-typo[data-typo-id="${cssEscapeId(typoId)}"]`).forEach((node) => {
      node.classList.toggle("typo-active", active);
      node.classList.toggle("typo-hover", hover);
    });
  }
  if (rtId) {
    sheet.querySelectorAll(`.rt-abbr[data-rt-id="${cssEscapeId(rtId)}"]`).forEach((node) => {
      node.classList.toggle("rt-active", active);
      node.classList.toggle("rt-hover", hover);
    });
  }
  if (glossId) {
    sheet.querySelectorAll(`[data-gloss-id="${cssEscapeId(glossId)}"]`).forEach((node) => {
      node.classList.toggle("gloss-active", active);
      node.classList.toggle("gloss-hover", hover);
    });
  }
}

function getAnchorRect(el, point = null) {
  const rects =
    typeof el.getClientRects === "function"
      ? Array.from(el.getClientRects()).filter((r) => r.width > 0 || r.height > 0)
      : [];
  if (!rects.length) {
    return el.getBoundingClientRect();
  }
  if (point && Number.isFinite(point.x) && Number.isFinite(point.y)) {
    const hit = rects.find(
      (r) => point.x >= r.left - 2 && point.x <= r.right + 2 && point.y >= r.top - 4 && point.y <= r.bottom + 4
    );
    if (hit) return hit;
    let best = rects[0];
    let bestDist = Infinity;
    for (const r of rects) {
      const dy = point.y < r.top ? r.top - point.y : point.y > r.bottom ? point.y - r.bottom : 0;
      const dx = point.x < r.left ? r.left - point.x : point.x > r.right ? point.x - r.right : 0;
      const dist = dy * 1000 + dx;
      if (dist < bestDist) {
        bestDist = dist;
        best = r;
      }
    }
    return best;
  }
  return rects[0];
}

function hideRtPopover() {
  if (activePopoverTrigger) {
    activePopoverTrigger.removeAttribute("aria-describedby");
  }
  if (activeRtId || activeGlossId || activeTypoId) {
    setGroupHighlight(activeRtId, activeGlossId, activeTypoId, { active: false, hover: false });
  }
  activePopoverTrigger = null;
  activePopoverKey = null;
  activePopoverPinned = false;
  activePopoverScrollY = null;
  activeRtId = null;
  activeGlossId = null;
  activeTypoId = null;
  state.activePopoverMeta = null;

  const pop = document.getElementById("rt-popover");
  if (pop) {
    pop.classList.add("hidden");
    pop.classList.remove("is-gloss", "is-typo", "is-combined", "is-pinned");
  }
}

function showInlinePopover(el, { pin = false, point = null } = {}) {
  const pop = document.getElementById("rt-popover");
  const target = getInlineAnnotationTarget(el);
  if (!pop || !target) return;

  if (pin && activePopoverPinned && activePopoverKey === target.key && !pop.classList.contains("hidden")) {
    hideRtPopover();
    return;
  }
  if (
    !pin &&
    !activePopoverPinned &&
    activePopoverKey === target.key &&
    activePopoverTrigger === target.anchorEl &&
    !pop.classList.contains("hidden")
  ) {
    return;
  }

  if (activePopoverTrigger && activePopoverTrigger !== target.anchorEl) {
    activePopoverTrigger.removeAttribute("aria-describedby");
  }
  if (activeRtId || activeGlossId || activeTypoId) {
    setGroupHighlight(activeRtId, activeGlossId, activeTypoId, { active: false, hover: false });
  }

  activePopoverTrigger = target.anchorEl;
  activePopoverKey = target.key;
  activePopoverPinned = Boolean(pin);
  activePopoverScrollY = window.scrollY;
  activeRtId = target.rtId;
  activeGlossId = target.glossId;
  activeTypoId = target.typoId;

  target.anchorEl.setAttribute("aria-describedby", "rt-popover");
  setGroupHighlight(activeRtId, activeGlossId, activeTypoId, {
    active: activePopoverPinned,
    hover: !activePopoverPinned,
  });

  const hasTypo = Boolean(target.typoSugg);
  const hasRt = Boolean(target.rtText);
  const hasGloss = Boolean(target.glossText);
  const rowCount = (hasTypo ? 1 : 0) + (hasRt ? 1 : 0) + (hasGloss ? 1 : 0);
  pop.classList.toggle("is-typo", hasTypo);
  pop.classList.toggle("is-gloss", hasGloss);
  pop.classList.toggle("is-combined", rowCount > 1);
  pop.classList.toggle("is-pinned", Boolean(pin));

  const segEl = el.closest?.(".segment-block[data-seg]");
  const segIndex = segEl ? Number(segEl.dataset.seg) || null : null;
  state.activePopoverMeta = pin
    ? {
        segIndex,
        anchorText: (target.anchorEl.textContent || "").trim(),
        rtId: target.rtId,
        rtText: target.rtText,
        glossId: target.glossId,
        glossPhrase: target.glossPhrase,
        glossText: target.glossText,
        typoId: target.typoId,
        typoOrig: target.typoOrig,
        typoSugg: target.typoSugg,
        typoNote: target.typoNote,
      }
    : null;

  const dict = t();
  if (rowCount === 1 && hasRt && !pin) {
    pop.textContent = target.rtText;
  } else {
    const parts = [];
    if (hasTypo) {
      parts.push(`
        <div class="rt-popover-row rt-popover-typo-row" dir="rtl">
          <div class="rt-popover-typo-header">
            <span class="rt-popover-typo-tag" ${uiDirAttr()}>${esc(dict.popoverTypoTag)}</span>
            <span class="rt-popover-typo-sugg">${esc(target.typoSugg)}</span>
          </div>
          ${target.typoNote ? `<span class="rt-popover-typo-note">${esc(target.typoNote)}</span>` : ""}
        </div>
      `);
    }
    if (hasRt) {
      parts.push(`
        <div class="rt-popover-row rt-popover-rt-row" dir="rtl">
          <span class="rt-popover-tag" ${uiDirAttr()}>${esc(dict.popoverAbbrTag)}</span>
          <span class="rt-popover-rt-text">${esc(target.rtText)}</span>
        </div>
      `);
    }
    if (hasGloss) {
      parts.push(`
        <div class="rt-popover-row rt-popover-gloss-row" dir="rtl">
          ${target.glossPhrase ? `<span class="rt-popover-gloss-phrase">${esc(target.glossPhrase)}</span>` : ""}
          <span class="rt-popover-gloss-text">${esc(target.glossText)}</span>
        </div>
      `);
    }
    if (pin) {
      parts.push(`
        <div class="rt-popover-actions" ${uiDirAttr()}>
          <button type="button" class="rt-popover-report-btn" id="btn-popover-report">${esc(dict.reportMistakeItemBtn)}</button>
        </div>
      `);
    }
    pop.innerHTML = parts.join("");
  }

  pop.style.left = "-9999px";
  pop.style.top = "-9999px";
  pop.classList.remove("hidden");

  const elRect = getAnchorRect(target.anchorEl, point);
  const popRect = pop.getBoundingClientRect();
  const pad = 12;
  const gap = 8;
  const topBarBottom = document.querySelector(".top-bar")?.getBoundingClientRect().bottom || 0;
  const topSafe = Math.max(pad, topBarBottom + 6);

  let left = elRect.left + elRect.width / 2 - popRect.width / 2;
  left = Math.max(pad, Math.min(window.innerWidth - popRect.width - pad, left));

  let top = elRect.top - popRect.height - gap;
  if (top < topSafe) {
    top = Math.min(window.innerHeight - popRect.height - pad, Math.max(topSafe, elRect.bottom + gap));
  }

  pop.style.left = `${Math.round(left)}px`;
  pop.style.top = `${Math.round(top)}px`;
}

function pulseGlossGroup(glossId) {
  const sheet = document.getElementById("sefer-sheet");
  if (!sheet || !glossId) return;
  if (glossPulseTimer) {
    clearTimeout(glossPulseTimer);
    glossPulseTimer = null;
  }
  if (glossPulseId) {
    sheet.querySelectorAll(`[data-gloss-id="${cssEscapeId(glossPulseId)}"]`).forEach((node) => {
      node.classList.remove("gloss-pulse");
    });
  }
  glossPulseId = glossId;
  sheet.querySelectorAll(`[data-gloss-id="${cssEscapeId(glossId)}"]`).forEach((node) => {
    node.classList.add("gloss-pulse");
  });
  glossPulseTimer = setTimeout(() => {
    if (glossPulseId) {
      document
        .getElementById("sefer-sheet")
        ?.querySelectorAll(`[data-gloss-id="${cssEscapeId(glossPulseId)}"]`)
        .forEach((node) => node.classList.remove("gloss-pulse"));
    }
    glossPulseId = null;
    glossPulseTimer = null;
  }, 1400);
}

function syncTopBarHeight() {
  const h = Math.round(document.querySelector(".top-bar")?.getBoundingClientRect().height || 60);
  document.documentElement.style.setProperty("--topbar-h", `${h}px`);
}

function syncBodyScrollLock() {
  const tocOpen =
    window.innerWidth <= MOBILE_BREAKPOINT &&
    Boolean(document.getElementById("toc-sidebar")?.classList.contains("open"));
  const drawerDocked = Boolean(document.getElementById("workspace")?.classList.contains("drawer-docked"));
  const drawerOpen =
    !drawerDocked &&
    Boolean(
      document.getElementById("source-drawer") &&
        !document.getElementById("source-drawer").classList.contains("hidden")
    );
  const modalOpen = Boolean(
    document.getElementById("modal-backdrop") &&
      !document.getElementById("modal-backdrop").classList.contains("hidden")
  );
  document.body.classList.toggle("overlay-open", tocOpen || drawerOpen || modalOpen);
}

function syncMobileTocA11y() {
  const sidebar = document.getElementById("toc-sidebar");
  if (!sidebar) return;
  const isMobile = window.innerWidth <= MOBILE_BREAKPOINT;
  const isOpen = sidebar.classList.contains("open");
  if (isMobile) {
    sidebar.inert = !isOpen;
    sidebar.setAttribute("aria-hidden", String(!isOpen));
    if (isOpen) {
      sidebar.setAttribute("role", "dialog");
      sidebar.setAttribute("aria-modal", "true");
    } else {
      sidebar.removeAttribute("role");
      sidebar.removeAttribute("aria-modal");
    }
  } else {
    sidebar.inert = false;
    sidebar.removeAttribute("aria-hidden");
    sidebar.removeAttribute("role");
    sidebar.removeAttribute("aria-modal");
  }
}

function openMobileControls() {
  closeMobileToc();
  const panel = document.getElementById("toolbar-actions");
  const btn = document.getElementById("btn-mobile-controls");
  if (panel) panel.classList.add("mobile-open");
  if (btn) {
    btn.classList.add("active");
    btn.setAttribute("aria-expanded", "true");
  }
}

function closeMobileControls({ restoreFocus = false } = {}) {
  const panel = document.getElementById("toolbar-actions");
  const btn = document.getElementById("btn-mobile-controls");
  const wasOpen = Boolean(panel?.classList.contains("mobile-open"));
  if (panel) panel.classList.remove("mobile-open");
  if (btn) {
    btn.classList.remove("active");
    btn.setAttribute("aria-expanded", "false");
    if (restoreFocus && wasOpen && btn.offsetParent !== null) {
      btn.focus();
    }
  }
}

function openMobileToc({ focusTarget = "close" } = {}) {
  closeMobileControls();
  const sidebar = document.getElementById("toc-sidebar");
  const backdrop = document.getElementById("toc-backdrop");
  const btn = document.getElementById("btn-mobile-toc");

  document.querySelectorAll(".axis-tab").forEach((b) => {
    const active = b.dataset.axis === state.tocAxis;
    b.classList.toggle("active", active);
    if (active) b.setAttribute("aria-current", "true");
    else b.removeAttribute("aria-current");
  });
  const tocSearchEl = document.getElementById("toc-search");
  if (tocSearchEl && tocSearchEl.value !== state.tocQuery && document.activeElement !== tocSearchEl) {
    tocSearchEl.value = state.tocQuery;
  }
  if (state.toc && !document.getElementById("toc-tree")?.children.length) {
    renderToc();
  } else {
    syncTocStickyOffsets();
  }

  if (sidebar) sidebar.classList.add("open");
  if (backdrop) backdrop.classList.remove("hidden");
  if (btn) btn.setAttribute("aria-expanded", "true");
  syncMobileTocA11y();
  syncBodyScrollLock();

  sidebar?.querySelector(".toc-maamar-btn.active")?.scrollIntoView({ block: "nearest" });
  if (focusTarget === "search") {
    document.getElementById("toc-search")?.focus();
  } else {
    document.getElementById("btn-close-toc")?.focus();
  }
}

function closeMobileToc({ restoreFocus = false } = {}) {
  const sidebar = document.getElementById("toc-sidebar");
  const backdrop = document.getElementById("toc-backdrop");
  const btn = document.getElementById("btn-mobile-toc");
  const wasOpen = Boolean(sidebar?.classList.contains("open"));
  if (sidebar) sidebar.classList.remove("open");
  if (backdrop) backdrop.classList.add("hidden");
  if (btn) btn.setAttribute("aria-expanded", "false");
  syncMobileTocA11y();
  syncBodyScrollLock();
  if (restoreFocus && wasOpen && btn && btn.offsetParent !== null) {
    btn.focus();
  }
}

/* ==========================================================================
   STATIC DOM LOCALIZATION & EXPLICIT `dir="ltr"` / `dir="rtl"` BINDING
   ========================================================================== */

function updateTrustPillText() {
  const pill = document.getElementById("trust-pill-text");
  const btn = document.getElementById("btn-audit-modal");
  if (!pill) return;
  const dir = uiDir();
  pill.setAttribute("dir", dir);
  if (btn) btn.setAttribute("dir", dir);

  if (!state.manifest) {
    pill.textContent = t().trustDefault;
    return;
  }
  const vs = state.manifest.verification_summary;
  const totalVerifiedLinks =
    (vs.citations_verified_deterministic || 0) +
    (vs.citations_verified_blind_agent || 0) +
    (vs.parallels_verified_blind_agent || 0);
  pill.textContent = t().trustSummary(vs.total_maamarim, totalVerifiedLinks);
}

function applyStaticUiLanguage() {
  const dict = t();
  const dir = uiDir();
  document.title = dict.pageTitle;
  document.documentElement.setAttribute("data-ui-lang", state.uiLang);

  document.querySelectorAll(".lang-btn").forEach((btn) => {
    const active = btn.dataset.lang === state.uiLang;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  });

  // Set explicit `dir="ltr"` (when English) or `dir="rtl"` (when Hebrew) on all static UI chrome containers
  const chromeSelectors = [
    "#brand-home",
    ".brand-titles",
    ".main-tabs",
    ".main-tab",
    "#toolbar-actions",
    ".font-controls",
    ".toc-mobile-bar",
    ".toc-header",
    ".toc-axis-tabs",
    ".study-controls-bar",
    ".mode-segmented",
    ".index-hero",
    ".index-subtabs",
    "#source-corpus-pills",
    ".drawer-header",
    "#drawer-title",
    ".modal-header",
  ];
  document.querySelectorAll(chromeSelectors.join(",")).forEach((el) => {
    el.setAttribute("dir", dir);
  });

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (typeof dict[key] === "string") {
      el.textContent = dict[key];
      el.setAttribute("dir", dir);
    }
  });

  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.dataset.i18nPlaceholder;
    if (typeof dict[key] === "string") {
      el.setAttribute("placeholder", dict[key]);
      el.setAttribute("dir", dir);
    }
  });

  document.querySelectorAll("[data-i18n-title]").forEach((el) => {
    const key = el.dataset.i18nTitle;
    if (typeof dict[key] === "string") {
      el.setAttribute("title", dict[key]);
      if (!el.classList.contains("lang-btn") && el.id !== "lang-switcher") {
        el.setAttribute("dir", dir);
      }
    }
  });

  document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    const key = el.dataset.i18nAria;
    if (typeof dict[key] === "string") {
      el.setAttribute("aria-label", dict[key]);
      if (!el.classList.contains("lang-btn") && el.id !== "lang-switcher") {
        el.setAttribute("dir", dir);
      }
    }
  });

  const nikudBtn = document.getElementById("btn-toggle-nikud");
  const punctBtn = document.getElementById("btn-toggle-punct");
  if (nikudBtn) {
    nikudBtn.classList.toggle("active", state.showNikud);
    nikudBtn.setAttribute("aria-pressed", String(state.showNikud));
  }
  if (punctBtn) {
    punctBtn.classList.toggle("active", state.showPunct);
    punctBtn.setAttribute("aria-pressed", String(state.showPunct));
  }

  applyTheme(document.documentElement.getAttribute("data-theme") || "light", false);
  updateTrustPillText();
  syncTopBarHeight();
}

function setUiLanguage(lang) {
  if (lang !== "he" && lang !== "en") return;
  state.uiLang = lang;
  try {
    localStorage.setItem("sm_ui_lang", lang);
  } catch {
    // ignore storage errors in restricted contexts
  }

  applyStaticUiLanguage();
  updateDocumentTitle();

  if (state.toc) renderToc();
  if (state.currentMaamar) renderSeferSheet();
  if (state.sources) {
    renderSourceCorpusPills();
    renderSourcesView();
  }
  if (state.topics) renderTopicsView();
  if (state.themes) renderThemesView();

  const drawer = document.getElementById("source-drawer");
  if (drawer && !drawer.classList.contains("hidden")) {
    if (state.activeDrawerCit) renderCitationDrawer(state.activeDrawerCit, state.activeDrawerAnchorIdx || 0);
    else if (state.activeDrawerParallel) renderParallelDrawer(state.activeDrawerParallel);
    else if (state.activeDrawerAuditId) renderAuditDrawer(state.activeDrawerAuditId);
    else if (state.activeDrawerSelfRef) renderSelfRefDrawer(state.activeDrawerSelfRef);
  }
  const modal = document.getElementById("modal-backdrop");
  if (modal && !modal.classList.contains("hidden")) {
    if (state.activeModalType === "provenance") {
      renderProvenanceModal();
    } else if (state.activeModalType === "study") {
      openStudyHubModal();
    } else if (state.activeModalType === "mistakes") {
      renderMistakeModalBody();
    } else if (state.activeModalType === "shortcuts") {
      openShortcutsModal();
    } else if (state.activeModalType === "print") {
      openPrintModal();
    } else if (state.activeModalType === "search") {
      const heading = document.getElementById("modal-heading");
      if (heading) {
        heading.textContent = t().searchModalTitle;
        heading.setAttribute("dir", uiDir());
      }
      const searchInput = document.getElementById("fulltext-search-input");
      if (searchInput) {
        searchInput.setAttribute("placeholder", t().searchModalPlaceholder);
        searchInput.setAttribute("dir", uiDir());
        searchInput.dispatchEvent(new Event("input"));
      }
    }
  }
  const prefsPop = document.getElementById("display-prefs-popover");
  if (prefsPop && !prefsPop.classList.contains("hidden")) {
    renderDisplayPrefsPopover();
  }
}

/* ==========================================================================
   ROUTE HELPERS, SCROLL-SPY & DECLARATIVE ROUTE SYNCHRONIZATION
   ========================================================================== */

function getDefaultMaamarId() {
  return state.flatTocList[0]?.maamar_id || null;
}

function getReaderBaseRoute(overrides = {}) {
  return {
    view: "reader",
    maamarId: state.currentMaamarId || getDefaultMaamarId(),
    seg: null,
    sub: null,
    footnote: null,
    anchor: null,
    audit: null,
    parallel: null,
    selfref: null,
    kushya: null,
    mode: state.studyMode,
    revealed: [],
    axis: state.tocAxis,
    q: state.tocQuery,
    modal: null,
    ...overrides,
  };
}

function getCurrentStateRoute(overrides = {}) {
  const modal = state.isProvenanceModalOpen ? "provenance" : null;
  if (state.activeView === "topics") {
    return {
      view: "topics",
      subtab: state.topicSubtab,
      q: state.topicQuery,
      modal,
      ...overrides,
    };
  }
  if (state.activeView === "sources") {
    return {
      view: "sources",
      corpus: state.sourceCorpusFilter,
      q: state.sourceQuery,
      modal,
      ...overrides,
    };
  }
  if (state.activeView === "themes") {
    return {
      view: "themes",
      themeId: state.focusedThemeId,
      modal,
      ...overrides,
    };
  }
  return getReaderBaseRoute({
    seg: state.currentSegIndex,
    sub: state.currentSubSegIndex,
    footnote: state.activeDrawerFootnoteNum ? String(state.activeDrawerFootnoteNum) : null,
    anchor: state.activeDrawerFootnoteNum ? state.activeDrawerAnchorIdx : null,
    audit: state.activeDrawerAuditId,
    parallel: state.activeDrawerParallelId,
    selfref: state.activeDrawerSelfRefId,
    kushya: state.highlightedKushyaId,
    revealed: serializeRevealedSet(state.kinyanRevealed),
    modal,
    ...overrides,
  });
}

function buildMaamarUrl(
  maamarId,
  {
    seg = null,
    sub = null,
    kushya = null,
    footnote = null,
    anchor = null,
    audit = null,
    parallel = null,
    selfref = null,
    preserveReaderPrefs = true,
  } = {}
) {
  return router.buildUrl({
    view: "reader",
    maamarId,
    seg,
    sub,
    kushya,
    footnote,
    anchor,
    audit,
    parallel,
    selfref,
    mode: preserveReaderPrefs ? state.studyMode : "elucidated",
    revealed: [],
    axis: preserveReaderPrefs ? state.tocAxis : "parsha",
    q: preserveReaderPrefs ? state.tocQuery : "",
    modal: null,
  });
}

function buildTopicsUrl(subtab = state.topicSubtab, q = state.topicQuery) {
  return router.buildUrl({
    view: "topics",
    subtab,
    q,
  });
}

function buildSourcesUrl(corpus = state.sourceCorpusFilter, q = state.sourceQuery) {
  return router.buildUrl({
    view: "sources",
    corpus,
    q,
  });
}

function buildThemesUrl(themeId = null) {
  return router.buildUrl({
    view: "themes",
    themeId,
  });
}

function findSubSegForCitation(maamar, cit) {
  if (!maamar || !cit || !state.showPunct) return null;
  const seg = (maamar.segments || []).find((s) => s.seg_index === cit.seg_index);
  if (!seg || (seg.discourse_role === "year_header" && seg.source_raw.length < 40)) return null;
  const subs = seg.editorial?.sub_segments;
  if (!Array.isArray(subs) || subs.length < 2) return null;
  const pos = cit.source_anchor?.char_start ?? 0;
  const match = subs.find((sub) => pos >= sub.raw_start && pos <= sub.raw_end);
  return match ? match.sub_index : subs[0].sub_index;
}

function findSegmentTargetEl(seg, sub = null) {
  if (seg && sub) {
    const subEl = document.getElementById(`seg-${seg}-${sub}`);
    if (subEl) return subEl;
  }
  if (seg) {
    return document.getElementById(`seg-${seg}`);
  }
  return null;
}

function syncActiveSegmentHighlight(seg, sub) {
  const sheet = document.getElementById("sefer-sheet");
  if (!sheet) return;
  sheet.querySelectorAll(".is-active-seg").forEach((el) => el.classList.remove("is-active-seg"));
  if (!seg) return;
  const target = findSegmentTargetEl(seg, sub);
  if (target) target.classList.add("is-active-seg");
}

function updateDocumentTitle() {
  const dict = t();
  if (state.activeView === "topics") {
    document.title = `${dict.tabTopics} | ${dict.brandMain}`;
  } else if (state.activeView === "sources") {
    document.title = `${dict.tabSources} | ${dict.brandMain}`;
  } else if (state.activeView === "themes") {
    const thm = state.focusedThemeId
      ? (state.themes?.themes || []).find((x) => x.theme_id === state.focusedThemeId)
      : null;
    document.title = thm
      ? `${thm.title_he} | ${dict.brandMain}`
      : `${dict.tabThemes} | ${dict.brandMain}`;
  } else {
    const tocEntry = state.currentMaamarId ? state.tocById[state.currentMaamarId] : null;
    document.title = tocEntry ? `${tocEntry.header_he} | ${dict.brandMain}` : dict.pageTitle;
  }
}

function detectVisibleReaderPosition() {
  if (window.scrollY < 90) {
    return { seg: null, sub: null };
  }
  const segBlocks = Array.from(document.querySelectorAll("#sefer-sheet .segment-block[data-seg]"));
  if (!segBlocks.length) return { seg: null, sub: null };

  const readingLine = Math.round((document.querySelector(".top-bar")?.getBoundingClientRect().height || 60) + 48);
  let activeBlock = null;
  for (const block of segBlocks) {
    if (block.getBoundingClientRect().top <= readingLine) {
      activeBlock = block;
    } else {
      break;
    }
  }
  if (!activeBlock) return { seg: null, sub: null };

  const segNum = Number(activeBlock.dataset.seg) || null;
  if (!segNum) return { seg: null, sub: null };

  const subBlocks = Array.from(activeBlock.querySelectorAll(".sub-segment-block[data-sub]"));
  let subNum = null;
  if (subBlocks.length > 0) {
    let activeSub = subBlocks[0];
    for (const sb of subBlocks) {
      if (sb.getBoundingClientRect().top <= readingLine) {
        activeSub = sb;
      } else {
        break;
      }
    }
    subNum = Number(activeSub.dataset.sub) || null;
  }
  return { seg: segNum, sub: subNum };
}

function setActiveMainViewDom(viewName) {
  state.activeView = viewName;
  document.getElementById("workspace")?.setAttribute("data-active-view", viewName);
  document.querySelectorAll(".main-tab").forEach((tab) => {
    const active = tab.dataset.view === viewName;
    tab.classList.toggle("active", active);
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  });
  document.querySelectorAll(".view-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `view-${viewName}`);
  });
}

function syncStaticLinkHrefs() {
  const readerHref = state.lastReaderRoute
    ? router.buildUrl(state.lastReaderRoute)
    : "/";
  const topicsHref = state.lastTopicsRoute
    ? router.buildUrl(state.lastTopicsRoute)
    : "/topics";
  const sourcesHref = state.lastSourcesRoute
    ? router.buildUrl(state.lastSourcesRoute)
    : "/sources";
  const themesHref = state.lastThemesRoute
    ? router.buildUrl(state.lastThemesRoute)
    : "/themes";

  document.querySelectorAll(".main-tab").forEach((tab) => {
    const v = tab.dataset.view;
    if (v === "reader") tab.setAttribute("href", readerHref);
    else if (v === "topics") tab.setAttribute("href", topicsHref);
    else if (v === "sources") tab.setAttribute("href", sourcesHref);
    else if (v === "themes") tab.setAttribute("href", themesHref);
  });

  const auditBtn = document.getElementById("btn-audit-modal");
  if (auditBtn) {
    auditBtn.setAttribute(
      "href",
      router.buildUrl(getCurrentStateRoute({ modal: "provenance" }))
    );
  }

  const readerCurId = state.currentMaamarId || getDefaultMaamarId();
  const baseReaderArgs = {
    maamarId: readerCurId,
    seg: state.currentSegIndex,
    sub: state.currentSubSegIndex,
    footnote: state.activeDrawerFootnoteNum ? String(state.activeDrawerFootnoteNum) : null,
    audit: state.activeDrawerAuditId,
    parallel: state.activeDrawerParallelId,
    kushya: state.highlightedKushyaId,
    modal: state.isProvenanceModalOpen ? "provenance" : null,
  };

  document.querySelectorAll(".axis-tab").forEach((tab) => {
    const axis = tab.dataset.axis;
    const active = axis === state.tocAxis;
    tab.setAttribute(
      "href",
      router.buildUrl(
        getReaderBaseRoute({
          ...baseReaderArgs,
          revealed: serializeRevealedSet(state.kinyanRevealed),
          axis,
        })
      )
    );
    if (active) tab.setAttribute("aria-current", "true");
    else tab.removeAttribute("aria-current");
  });

  document.querySelectorAll(".study-mode-btn").forEach((tab) => {
    const mode = tab.dataset.mode;
    const active = mode === state.studyMode;
    tab.setAttribute(
      "href",
      router.buildUrl(
        getReaderBaseRoute({
          ...baseReaderArgs,
          mode,
          revealed: [],
        })
      )
    );
    if (active) tab.setAttribute("aria-current", "true");
    else tab.removeAttribute("aria-current");
  });

  document.querySelectorAll(".subtab-btn").forEach((tab) => {
    const subtab = tab.dataset.subtab;
    const active = subtab === state.topicSubtab;
    tab.setAttribute("href", buildTopicsUrl(subtab, state.topicQuery));
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  });

  document.querySelectorAll(".toc-maamar-btn[data-mid]").forEach((el) => {
    el.setAttribute("href", buildMaamarUrl(el.dataset.mid));
  });
  document.querySelectorAll(".maamar-footer-nav [data-nav-mid]").forEach((el) => {
    el.setAttribute("href", buildMaamarUrl(el.dataset.navMid));
  });
  document.querySelectorAll("[data-par-audit]").forEach((el) => {
    el.setAttribute(
      "href",
      router.buildUrl(getCurrentStateRoute({ audit: el.dataset.parAudit, footnote: null }))
    );
  });
  document.querySelectorAll("#source-corpus-pills .pill-filter[data-corp]").forEach((el) => {
    el.setAttribute("href", buildSourcesUrl(el.dataset.corp, state.sourceQuery));
  });
}

function applyRoute(route, navCtx = {}) {
  const info = navCtx.info || null;

  // Synchronous fast paths so silent scroll/search URL replacements commit immediately
  if (info?.source === "scroll-sync") {
    state.currentSegIndex = route.seg;
    state.currentSubSegIndex = route.sub;
    syncActiveSegmentHighlight(route.seg, route.sub);
    state.lastReaderRoute = { ...route, view: "reader", modal: null };
    syncStaticLinkHrefs();
    return;
  }
  if (info?.source === "search-input") {
    if (route.view === "reader") {
      state.lastReaderRoute = { ...route, view: "reader", modal: null };
    } else if (route.view === "topics") {
      state.lastTopicsRoute = { ...route, view: "topics", modal: null };
    } else if (route.view === "sources") {
      state.lastSourcesRoute = { ...route, view: "sources", modal: null };
    }
    syncStaticLinkHrefs();
    return;
  }

  clearTimeout(scrollSpyTimer);
  routeTransitionDepth++;
  return (async () => {
    try {
      hideRtPopover();
      closeMobileControls();

    const prevView = state.activeView;
    const prevMaamarId = state.currentMaamarId;
    const prevSeg = state.currentSegIndex;
    const prevSub = state.currentSubSegIndex;
    const prevFootnote = state.activeDrawerFootnoteNum ? String(state.activeDrawerFootnoteNum) : null;
    const prevAnchor = state.activeDrawerAnchorIdx;
    const prevAudit = state.activeDrawerAuditId;
    const prevParallel = state.activeDrawerParallelId;
    const prevSelfref = state.activeDrawerSelfRefId;
    const prevModal = state.isProvenanceModalOpen ? "provenance" : null;
    const prevKushya = state.highlightedKushyaId;
    const prevMode = state.studyMode;
    const prevAxis = state.tocAxis;
    const prevQuery = state.tocQuery;

    const targetView =
      route.view === "topics" || route.view === "sources" || route.view === "themes"
        ? route.view
        : "reader";

    const fallbackId = targetView === "reader" ? getDefaultMaamarId() : null;
    const resolvedMaamarId =
      targetView === "reader"
        ? route.maamarId && state.tocById[route.maamarId]
          ? route.maamarId
          : fallbackId
        : null;

    const keepMobileTocOpen =
      targetView === "reader" &&
      prevView === "reader" &&
      resolvedMaamarId === prevMaamarId &&
      route.seg === prevSeg &&
      route.sub === prevSub &&
      route.footnote === prevFootnote &&
      (route.anchor || null) === (prevAnchor || null) &&
      route.audit === prevAudit &&
      route.parallel === prevParallel &&
      route.selfref === prevSelfref &&
      route.modal === prevModal &&
      route.kushya === prevKushya &&
      route.mode === prevMode &&
      (route.axis !== prevAxis || route.q !== prevQuery);

    if (!keepMobileTocOpen) {
      closeMobileToc();
    }

    setActiveMainViewDom(targetView);

    if (targetView === "reader") {
      const maamarId = resolvedMaamarId;
      const tocEntry = maamarId ? state.tocById[maamarId] : null;

      if (route.isUnknownPath || (route.maamarId && !state.tocById[route.maamarId])) {
        if (window.history?.replaceState && maamarId) {
          window.history.replaceState(null, "", router.buildUrl({ view: "reader", maamarId }));
        }
      }

      const nextRevealed = parseRevealedParam(route.revealed);
      const maamarChanged = maamarId !== prevMaamarId;
      if (maamarChanged) {
        state.iyunStreamFilter = "all";
        if (prevMaamarId && info?.source !== "return-trail" && !info?.isInitial) {
          const prevTitle = state.tocById[prevMaamarId]?.header_he || prevMaamarId;
          state.returnTrail.push({ maamarId: prevMaamarId, seg: prevSeg, sub: prevSub, titleHe: prevTitle });
          if (state.returnTrail.length > 6) state.returnTrail.shift();
        }
      }
      const tocChanged = maamarChanged || route.axis !== state.tocAxis || route.q !== state.tocQuery;
      const sheetChanged =
        maamarChanged ||
        route.mode !== state.studyMode ||
        route.kushya !== state.highlightedKushyaId ||
        !setsEqual(nextRevealed, state.kinyanRevealed);
      const segChanged = route.seg !== prevSeg || route.sub !== prevSub;

      state.currentMaamarId = maamarId;
      state.currentSegIndex = route.seg;
      state.currentSubSegIndex = route.sub;
      state.tocAxis = route.axis;
      state.tocQuery = route.q;
      state.studyMode = route.mode;
      state.highlightedKushyaId = route.kushya;
      state.kinyanRevealed = nextRevealed;

      document.querySelectorAll(".axis-tab").forEach((b) => {
        const active = b.dataset.axis === state.tocAxis;
        b.classList.toggle("active", active);
      });
      document.querySelectorAll(".study-mode-btn").forEach((b) => {
        const active = b.dataset.mode === state.studyMode;
        b.classList.toggle("active", active);
      });
      const tocSearchEl = document.getElementById("toc-search");
      if (tocSearchEl && tocSearchEl.value !== state.tocQuery && document.activeElement !== tocSearchEl) {
        tocSearchEl.value = state.tocQuery;
      }

      if (tocChanged || !document.getElementById("toc-tree")?.children.length) {
        renderToc();
      }

      if (tocEntry && !state.maamarCache[maamarId]) {
        document.getElementById("sefer-sheet").innerHTML =
          `<div class="loading-state" ${uiDirAttr()}>${esc(t().loadingMaamarPrefix)} <bdi dir="rtl">${esc(tocEntry.header_he)}</bdi>...</div>`;
        const loaded = await loadData(tocEntry.shard_path);
        if (navCtx.signal?.aborted) return;
        state.maamarCache[maamarId] = loaded;
      }

      if (maamarId && state.maamarCache[maamarId]) {
        state.currentMaamar = state.maamarCache[maamarId];
        ensureAuditsForSection(state.currentMaamar.section_id || tocEntry?.section_id);
        setLastRead({
          maamarId,
          segIndex: route.seg || 1,
          subIndex: route.sub || null,
          titleHe: tocEntry?.header_he || state.currentMaamar.header_he || "",
        });
      }

      if (sheetChanged || maamarChanged || !document.getElementById("sefer-sheet")?.querySelector(".running-folio-head")) {
        suppressScrollSpyUntil = performance.now() + 350;
        renderSeferSheet();
      }
      syncActiveSegmentHighlight(route.seg, route.sub);
      renderMiniOutline();
      updateReadingProgress();
      syncDrawerDockLayout();

      state.lastReaderRoute = {
        ...route,
        view: "reader",
        maamarId,
        modal: null,
      };

      const overlayChanged =
        route.footnote !== prevFootnote ||
        (route.anchor || null) !== (prevAnchor || null) ||
        route.audit !== prevAudit ||
        route.parallel !== prevParallel ||
        route.selfref !== prevSelfref ||
        route.modal !== prevModal;
      if (overlayChanged) {
        suppressScrollSpyUntil = Math.max(suppressScrollSpyUntil, performance.now() + 350);
      }
      const overlayOnly =
        !maamarChanged &&
        !info?.isInitial &&
        prevView === "reader" &&
        overlayChanged &&
        !info?.forceScroll;
      const kushyaActivated = Boolean(route.kushya && route.kushya !== prevKushya);
      const kushyaToggledOff = !maamarChanged && prevKushya && !route.kushya;
      const isPrefOnly =
        !maamarChanged &&
        prevView === "reader" &&
        !info?.forceScroll &&
        info?.source !== "kushya" &&
        !kushyaActivated &&
        (route.axis !== prevAxis ||
          route.q !== prevQuery ||
          info?.source === "reveal" ||
          route.mode !== prevMode ||
          kushyaToggledOff);

      if (info?.isInitial) {
        if (route.seg) {
          clearTimeout(scrollSpyTimer);
          suppressScrollSpyUntil = performance.now() + 900;
          findSegmentTargetEl(route.seg, route.sub)?.scrollIntoView({
            behavior: "auto",
            block: route.kushya ? "center" : "start",
          });
        }
      } else if (!overlayOnly && !isPrefOnly) {
        if (
          route.seg &&
          (segChanged ||
            info?.forceScroll ||
            info?.source === "kushya" ||
            kushyaActivated ||
            (!maamarChanged &&
              route.kushya === prevKushya &&
              route.mode === prevMode &&
              route.axis === prevAxis &&
              route.q === prevQuery))
        ) {
          clearTimeout(scrollSpyTimer);
          suppressScrollSpyUntil = performance.now() + 900;
          findSegmentTargetEl(route.seg, route.sub)?.scrollIntoView({
            behavior: navCtx.navigationType === "traverse" ? "auto" : "smooth",
            block: route.kushya ? "center" : "start",
          });
        } else if (maamarChanged || prevView !== "reader") {
          clearTimeout(scrollSpyTimer);
          suppressScrollSpyUntil = performance.now() + 900;
          window.scrollTo({
            top: 0,
            behavior: navCtx.navigationType === "traverse" ? "auto" : "smooth",
          });
        }
      }

      if (route.footnote) {
        await Promise.all([
          ensureAuditsForSection(state.currentMaamar?.section_id),
          state.unresolvedReady,
          state.collectiveMotifsReady,
        ]);
        if (navCtx.signal?.aborted) return;
        const numberedCits = getNumberedCitations(state.currentMaamar);
        const cit = resolveCitationParam(numberedCits, route.footnote);
        if (cit) {
          renderCitationDrawer(cit, route.anchor || 0);
        } else {
          closeDrawerDom();
        }
      } else if (route.audit) {
        await ensureAuditLoaded(route.audit, state.currentMaamar?.section_id);
        if (navCtx.signal?.aborted) return;
        renderAuditDrawer(route.audit);
      } else if (route.parallel) {
        await ensureAuditsForSection(state.currentMaamar?.section_id);
        if (navCtx.signal?.aborted) return;
        const parObj = (state.currentMaamar?.parallels || []).find((p) => p.parallel_id === route.parallel);
        if (parObj) {
          renderParallelDrawer(parObj);
        } else {
          closeDrawerDom();
        }
      } else if (route.selfref) {
        const srObj = (state.currentMaamar?.self_refs || []).find((s) => s.self_ref_id === route.selfref);
        if (srObj) {
          renderSelfRefDrawer(srObj);
        } else {
          closeDrawerDom();
        }
      } else {
        closeDrawerDom();
      }
    } else if (targetView === "topics") {
      closeDrawerDom();
      state.topicSubtab = route.subtab;
      state.topicQuery = route.q;
      state.lastTopicsRoute = { ...route, view: "topics", modal: null };

      document.querySelectorAll(".subtab-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.subtab === state.topicSubtab);
      });
      const topicSearchEl = document.getElementById("topic-search");
      if (topicSearchEl && topicSearchEl.value !== state.topicQuery && document.activeElement !== topicSearchEl) {
        topicSearchEl.value = state.topicQuery;
      }

      await renderTopicsView(navCtx.signal);
      if (navCtx.signal?.aborted) return;
      if (prevView !== "topics" && !info?.isInitial) {
        window.scrollTo({ top: 0, behavior: "auto" });
      }
    } else if (targetView === "sources") {
      closeDrawerDom();
      const validCorpus =
        route.corpus === "all" ||
        (state.sources?.corpora || []).some((c) => c.corpus_id === route.corpus)
          ? route.corpus
          : "all";
      state.sourceCorpusFilter = validCorpus;
      state.sourceQuery = route.q;
      state.lastSourcesRoute = { ...route, view: "sources", corpus: validCorpus, modal: null };

      const sourceSearchEl = document.getElementById("source-search");
      if (sourceSearchEl && sourceSearchEl.value !== state.sourceQuery && document.activeElement !== sourceSearchEl) {
        sourceSearchEl.value = state.sourceQuery;
      }

      renderSourceCorpusPills();
      renderSourcesView();
      if (prevView !== "sources" && !info?.isInitial) {
        window.scrollTo({ top: 0, behavior: "auto" });
      }
    } else if (targetView === "themes") {
      closeDrawerDom();
      state.focusedThemeId = route.themeId;
      state.lastThemesRoute = { ...route, view: "themes", modal: null };
      renderThemesView();

      if (route.themeId) {
        const thmEl = document.getElementById(`theme-${route.themeId}`);
        if (thmEl) {
          thmEl.scrollIntoView({
            behavior: info?.isInitial || navCtx.navigationType === "traverse" ? "auto" : "smooth",
            block: "start",
          });
        }
      } else if (prevView !== "themes" && !info?.isInitial) {
        window.scrollTo({ top: 0, behavior: "auto" });
      }
    }

    if (route.modal === "provenance") {
      renderProvenanceModal();
    } else {
      closeProvenanceModalDom();
    }

      syncStaticLinkHrefs();
      updateDocumentTitle();
    } finally {
      routeTransitionDepth = Math.max(0, routeTransitionDepth - 1);
    }
  })();
}

/* ==========================================================================
   INITIALIZATION
   ========================================================================== */

async function init() {
  applyTheme(document.documentElement.getAttribute("data-theme") || "light", false);
  document.documentElement.style.setProperty("--scale", state.fontScale);
  try {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (mq?.addEventListener) {
      mq.addEventListener("change", (e) => {
        let hasExplicit = false;
        try {
          const saved = localStorage.getItem("sm_theme");
          hasExplicit = saved === "dark" || saved === "light";
        } catch {
          hasExplicit = false;
        }
        if (!hasExplicit) {
          applyTheme(e.matches ? "dark" : "light", false);
        }
      });
    }
  } catch {
    // ignore matchMedia errors
  }

  applyStaticUiLanguage();
  applyDisplayPrefs();
  syncMistakeCountBadge();
  syncTopBarHeight();
  syncMobileTocA11y();
  bindGlobalEvents();
  if ("serviceWorker" in navigator && import.meta.env.PROD) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  const topBarEl = document.querySelector(".top-bar");
  if (topBarEl && typeof ResizeObserver === "function") {
    new ResizeObserver(() => syncTopBarHeight()).observe(topBarEl);
  }
  try {
    const [manifest, toc, topics, sources, themes] = await Promise.all([
      loadData("data/manifest.json"),
      loadData("data/toc.json"),
      loadData("data/indexes/topics.json"),
      loadData("data/indexes/sources.json"),
      loadData("data/themes.json"),
    ]);
    state.manifest = manifest;
    state.toc = toc;
    state.topics = topics;
    state.sources = sources;
    state.themes = themes;

    const graphPath = manifest.entrypoints?.beit_midrash_graph;
    state.graphReady = graphPath
      ? loadData(graphPath)
          .then((gDoc) => {
            state.graph = gDoc;
          })
          .catch(() => {
            state.graph = null;
          })
      : Promise.resolve();

    const collectiveMotifsPath = manifest.entrypoints?.collective_motifs;
    state.collectiveMotifsReady = collectiveMotifsPath
      ? loadData(collectiveMotifsPath)
          .then((cmDoc) => {
            state.collectiveMotifs = cmDoc;
            const byId = {};
            for (const m of cmDoc?.motifs || []) {
              if (m?.motif_id) byId[m.motif_id] = m;
            }
            state.collectiveMotifsById = byId;
          })
          .catch(() => {
            state.collectiveMotifs = null;
            state.collectiveMotifsById = {};
          })
      : Promise.resolve();

    state.auditsReady = loadData(manifest.entrypoints.audits)
      .then(async (audDoc) => {
        if (Array.isArray(audDoc?.audits)) {
          for (const a of audDoc.audits) {
            state.auditsById[a.audit_id] = a;
          }
          return;
        }
        if (audDoc && Array.isArray(audDoc.files)) {
          state.auditShardIndex = audDoc;
          const globalPath = manifest.entrypoints?.audits_global || "data/audits/global.json";
          try {
            const gDoc = await loadData(globalPath);
            for (const a of gDoc?.audits || []) {
              state.auditsById[a.audit_id] = a;
            }
          } catch {
            // ignore missing global shard
          }
          state.auditShardsLoaded.add("global");
        }
      })
      .catch(() => {});

    const unresPath = manifest.entrypoints?.unresolved_sources || "data/unresolved_sources.json";
    state.unresolvedReady = loadData(unresPath)
      .then((unresDoc) => {
        state.unresolvedById = {};
        state.unresolvedByCitId = {};
        state.unresolvedBySourceKey = {};
        for (const entry of unresDoc.entries || []) {
          if (entry.unresolved_id) state.unresolvedById[entry.unresolved_id] = entry;
          if (entry.citation_id) state.unresolvedByCitId[entry.citation_id] = entry;
          if (entry.source_key) {
            if (!state.unresolvedBySourceKey[entry.source_key]) {
              state.unresolvedBySourceKey[entry.source_key] = [];
            }
            state.unresolvedBySourceKey[entry.source_key].push(entry);
          }
        }
      })
      .catch(() => {});

    state.flatTocList = [];
    state.tocById = {};
    for (const vol of toc.volumes || []) {
      for (const sec of vol.sections || []) {
        for (const yr of sec.years || []) {
          for (const m of yr.maamarim || []) {
            const enriched = {
              ...m,
              volume_title_he: vol.title_he,
              section_id: sec.section_id,
              section_title_he: sec.title_he,
              year_he: yr.year_he,
              year_numeric: yr.year_numeric,
              historical_era: yr.historical_era,
              era_label_he: yr.era_label_he,
            };
            state.flatTocList.push(enriched);
            state.tocById[m.maamar_id] = enriched;
          }
        }
      }
    }

    updateTrustPillText();

    // Canonicalize legacy hash URLs (e.g., `/#vayeshev-5673-01` -> `/maamar/vayeshev-5673-01`)
    const initialParsed = router.getCurrentRoute();
    const legacyHash = window.location.hash.replace(/^#/, "");
    if (
      initialParsed.view === "reader" &&
      !initialParsed.maamarId &&
      !initialParsed.isUnknownPath &&
      legacyHash &&
      state.tocById[legacyHash]
    ) {
      const canonical = router.buildUrl({ view: "reader", maamarId: legacyHash });
      window.history.replaceState(null, "", canonical);
    }

    router.start((route, ctx) => applyRoute(route, ctx));
    await applyRoute(router.getCurrentRoute(), {
      navigationType: "initial",
      info: { isInitial: true },
      signal: null,
    });
  } catch (err) {
    document.getElementById("sefer-sheet").innerHTML =
      `<div class="loading-state" ${uiDirAttr()}>${esc(t().loadError(err.message))}</div>`;
  }
}

/* ==========================================================================
   MULTI-AXIS TABLE OF CONTENTS
   ========================================================================== */

function matchesTocQuery(entry, q) {
  if (!q) return true;
  return matchesQuery(
    [
      entry.header_he,
      entry.dibur_hamatchil_he,
      entry.one_line_summary_he,
      entry.year_he,
      String(entry.year_numeric || ""),
      entry.section_title_he,
      SECTION_LABELS_EN[entry.section_id] || "",
      entry.occasion_label_he,
      formatOccasionUi(entry.occasion_label_he, entry.year_numeric, entry.year_he),
    ],
    q,
    { domain: "toc" }
  );
}

function renderMaamarLinkHtml(entry) {
  const isActive = entry.maamar_id === state.currentMaamarId ? "active" : "";
  const dict = t();
  const dirAttr = uiDirAttr();
  const occUi = formatOccasionUi(entry.occasion_label_he || entry.year_he, entry.year_numeric, entry.year_he);
  const href = buildMaamarUrl(entry.maamar_id);
  const learned = isMaamarLearned(entry.maamar_id);
  const bookmarked = getBookmarks().some((b) => b.maamarId === entry.maamar_id);
  const badgesHtml =
    learned || bookmarked
      ? `<span class="toc-status-badges">${learned ? `<span class="toc-learned-mark" title="${esc(dict.learnedBadge)}">✓</span>` : ""}${bookmarked ? `<span class="toc-bookmark-mark" title="${esc(dict.bookmarkBtn)}">🔖</span>` : ""}</span>`
      : "";
  return `
    <a class="toc-maamar-btn ${isActive}" href="${esc(href)}" data-mid="${esc(entry.maamar_id)}"${isActive ? ' aria-current="page"' : ""}>
      <div class="toc-maamar-top" ${dirAttr}>
        <span class="toc-occ-pill" ${dirAttr}>${esc(occUi)}</span>
        <span class="toc-meta-mini" ${dirAttr}>${esc(dict.tocItemMeta(entry.stats.estimated_minutes, entry.stats.citation_count))}</span>
        ${badgesHtml}
      </div>
      <div class="toc-maamar-header" dir="rtl">${esc(entry.header_he)}</div>
      <div class="toc-maamar-dh" ${dirAttr}>
        <span ${dirAttr}>${esc(dict.tocDhPrefix)}</span>
        <bdi dir="rtl">${esc(entry.dibur_hamatchil_he)}</bdi>
      </div>
    </a>
  `;
}

const TOC_CHEVRON_SVG =
  '<svg class="toc-collapse-chevron" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';

function renderTocSectionBlock({ key, title, badgeText, bodyHtml, dirAttr, isSearchActive }) {
  const collapsed = !isSearchActive && state.collapsedTocGroups.has(key);
  return `
    <div class="toc-section-block${collapsed ? " collapsed" : ""}">
      <button
        type="button"
        class="toc-section-header"
        ${dirAttr}
        data-toc-collapse="${esc(key)}"
        aria-expanded="${collapsed ? "false" : "true"}"
      >
        <span class="toc-header-main" ${dirAttr}>
          ${TOC_CHEVRON_SVG}
          <span class="toc-header-title" ${dirAttr}>${esc(title)}</span>
        </span>
        <span class="toc-count-badge" ${dirAttr}>${esc(badgeText)}</span>
      </button>
      <div class="toc-section-body"${collapsed ? " hidden" : ""}>
        ${bodyHtml}
      </div>
    </div>
  `;
}

function renderTocYearGroup({ key, title, eraShort, itemsHtml, dirAttr, isSearchActive }) {
  const collapsed = !isSearchActive && state.collapsedTocGroups.has(key);
  return `
    <div class="toc-year-group${collapsed ? " collapsed" : ""}">
      <button
        type="button"
        class="toc-year-title toc-year-toggle"
        ${dirAttr}
        data-toc-collapse="${esc(key)}"
        aria-expanded="${collapsed ? "false" : "true"}"
      >
        <span class="toc-header-main" ${dirAttr}>
          ${TOC_CHEVRON_SVG}
          <span class="toc-header-title" ${dirAttr}>${esc(title)}</span>
        </span>
        <span class="era-tag" ${dirAttr}>${esc(eraShort)}</span>
      </button>
      <div class="toc-year-body"${collapsed ? " hidden" : ""}>
        ${itemsHtml}
      </div>
    </div>
  `;
}

function syncTocStickyOffsets() {
  const tree = document.getElementById("toc-tree");
  if (!tree) return;
  tree.querySelectorAll(".toc-section-block").forEach((block) => {
    const header = block.querySelector(":scope > .toc-section-header");
    if (header && header.offsetHeight > 0) {
      block.style.setProperty("--toc-section-header-h", `${header.offsetHeight}px`);
    }
  });
}

function renderToc() {
  const container = document.getElementById("toc-tree");
  if (!container || !state.toc) return;
  const dict = t();
  const dirAttr = uiDirAttr();
  const q = state.tocQuery.trim();
  const isSearchActive = Boolean(q);
  let html = "";
  const lastRead = getLastRead();
  if (!q && lastRead && lastRead.maamarId && lastRead.maamarId !== state.currentMaamarId && state.tocById[lastRead.maamarId]) {
    const lrHref = buildMaamarUrl(lastRead.maamarId, { seg: lastRead.segIndex, sub: lastRead.subIndex });
    html += `
      <div class="continue-reading-banner" ${dirAttr} style="margin:0.45rem 0.45rem 0.6rem;">
        <span>${esc(dict.continueReadingLabel)}</span>
        <a class="continue-reading-link" href="${esc(lrHref)}" dir="rtl">${esc(lastRead.titleHe || lastRead.maamarId)}</a>
      </div>
    `;
  }

  if (state.tocAxis === "parsha") {
    for (const vol of state.toc.volumes || []) {
      for (const sec of vol.sections || []) {
        let secItemsCount = 0;
        let yearsHtml = "";
        for (const yr of sec.years || []) {
          const matching = (yr.maamarim || [])
            .map((m) => state.tocById[m.maamar_id])
            .filter((m) => m && matchesTocQuery(m, q));
          if (!matching.length) continue;
          secItemsCount += matching.length;
          const eraShort = isEn()
            ? eraLabelUi(yr.historical_era, yr.era_label_he)
            : yr.era_label_he.split("–")[0];
          yearsHtml += renderTocYearGroup({
            key: `yr:parsha:${sec.section_id}:${yr.year_numeric}`,
            title: dict.tocYearPrefix(yr.year_he, yr.year_numeric),
            eraShort,
            itemsHtml: matching.map(renderMaamarLinkHtml).join(""),
            dirAttr,
            isSearchActive,
          });
        }
        if (secItemsCount > 0) {
          html += renderTocSectionBlock({
            key: `sec:parsha:${sec.section_id}`,
            title: sectionTitleUi(sec.section_id, sec.title_he),
            badgeText: dict.tocCountMaamarim(secItemsCount),
            bodyHtml: yearsHtml,
            dirAttr,
            isSearchActive,
          });
        }
      }
    }
  } else if (state.tocAxis === "year") {
    for (const cy of state.toc.chronological_years || []) {
      const matching = (cy.maamar_ids || [])
        .map((id) => state.tocById[id])
        .filter((m) => m && matchesTocQuery(m, q));
      if (!matching.length) continue;
      const yearSub = isEn()
        ? HISTORICAL_NOTES_EN[cy.year_numeric] || eraLabelUi(cy.historical_era, cy.historical_note_he)
        : cy.historical_note_he;
      const bodyHtml = `
        <div class="toc-year-title" ${dirAttr}>
          <span class="era-tag" ${dirAttr}>${esc(yearSub)}</span>
        </div>
        ${matching.map(renderMaamarLinkHtml).join("")}
      `;
      html += renderTocSectionBlock({
        key: `sec:year:${cy.year_numeric}`,
        title: dict.tocYearPrefix(cy.year_he, cy.year_numeric),
        badgeText: dict.tocCountMaamarim(matching.length),
        bodyHtml,
        dirAttr,
        isSearchActive,
      });
    }
  } else if (state.tocAxis === "occasions") {
    for (const bucket of state.toc.special_occasions_index || []) {
      const matching = (bucket.maamar_ids || [])
        .map((id) => state.tocById[id])
        .filter((m) => m && matchesTocQuery(m, q));
      if (!matching.length && q) continue;
      const enBucket = OCCASION_BUCKET_LABELS_EN[bucket.bucket_id];
      const bTitle = isEn() && enBucket ? enBucket.label : bucket.label_he;
      const bDesc = isEn() && enBucket ? enBucket.desc : bucket.description_he;
      const bodyHtml = `
        <div class="toc-year-title" ${dirAttr}>
          <span class="era-tag" ${dirAttr}>${esc(bDesc)}</span>
        </div>
        ${
          matching.length
            ? matching.map(renderMaamarLinkHtml).join("")
            : `<div ${dirAttr} style="padding:0.65rem 0.85rem;font-size:0.78rem;color:var(--ink-muted);">${esc(dict.tocFutureParshiyos)}</div>`
        }
      `;
      html += renderTocSectionBlock({
        key: `sec:occasions:${bucket.bucket_id}`,
        title: bTitle,
        badgeText: dict.tocCountMaamarim(matching.length),
        bodyHtml,
        dirAttr,
        isSearchActive,
      });
    }
  } else {
    const matching = state.flatTocList.filter((m) => matchesTocQuery(m, q));
    html = renderTocSectionBlock({
      key: "sec:headers:all",
      title: dict.tocAllHeaders,
      badgeText: String(matching.length),
      bodyHtml: matching.map(renderMaamarLinkHtml).join(""),
      dirAttr,
      isSearchActive,
    });
  }

  container.innerHTML =
    html || `<div ${dirAttr} style="padding:1.5rem;text-align:center;color:var(--ink-muted);">${esc(dict.tocNoMatches)}</div>`;
  syncTocStickyOffsets();
}

/* ==========================================================================
   SEFER READER & ANNOTATED SEGMENT RENDERING
   ========================================================================== */

function renderAnnotatedMakorHtml(
  seg,
  segCitations,
  rangeStart = 0,
  rangeEnd = seg.source_raw.length,
  buildCitHref = null,
  segSelfRefs = []
) {
  const raw = seg.source_raw;
  const pointed = state.showNikud ? seg.source_nikud : seg.source_raw;
  const rStart = Math.max(0, Math.min(raw.length, rangeStart));
  const rEnd = Math.max(rStart, Math.min(raw.length, rangeEnd));

  const rawToPointedStart = new Array(raw.length + 1);
  let pIdx = 0;
  for (let rIdx = 0; rIdx < raw.length; rIdx++) {
    rawToPointedStart[rIdx] = pIdx;
    if (raw === pointed) {
      pIdx++;
      continue;
    }
    if (/[\u0591-\u05C7]/.test(raw[rIdx])) {
      continue;
    }
    while (pIdx < pointed.length && /[\u0591-\u05C7]/.test(pointed[pIdx])) {
      pIdx++;
    }
    if (pIdx < pointed.length) pIdx++;
    while (pIdx < pointed.length && /[\u0591-\u05C7]/.test(pointed[pIdx])) {
      pIdx++;
    }
  }
  rawToPointedStart[raw.length] = pointed.length;

  const citEndMap = new Map();
  const normCits = [];
  for (const c of segCitations) {
    const anchorsList = [c.source_anchor, ...(Array.isArray(c.extra_anchors) ? c.extra_anchors : [])];
    for (let aIdx = 0; aIdx < anchorsList.length; aIdx++) {
      const anc = anchorsList[aIdx];
      if (!anc) continue;
      const cs = Math.max(rStart, Math.min(rEnd, anc.char_start));
      const ce = Math.max(cs, Math.min(rEnd, anc.char_end));
      if (ce <= cs) continue;
      normCits.push({ cs, ce, cit: c, anchorIdx: aIdx });
      if (!citEndMap.has(ce)) citEndMap.set(ce, []);
      citEndMap.get(ce).push({ cit: c, anchorIdx: aIdx });
    }
  }

  const normSelfRefs = [];
  for (const sr of segSelfRefs || []) {
    const anc = sr.source_anchor;
    if (!anc) continue;
    const cs = Math.max(rStart, Math.min(rEnd, anc.char_start));
    const ce = Math.max(cs, Math.min(rEnd, anc.char_end));
    if (ce <= cs) continue;
    normSelfRefs.push({ cs, ce, sr });
  }

  const rawRtSpans = (seg.rashei_tevos || [])
    .map((rt, idx) => ({ ...rt, _rtId: `s${seg.seg_index}-rt${idx}` }))
    .filter((rt) => rt.char_start >= rStart && rt.char_end > rt.char_start && rt.char_end <= rEnd)
    .sort((a, b) => a.char_start - b.char_start);
  const rtSpans = [];
  let lastRtEnd = rStart;
  for (const rt of rawRtSpans) {
    if (rt.char_start >= lastRtEnd) {
      rtSpans.push(rt);
      lastRtEnd = rt.char_end;
    }
  }

  const rawGlossSpans = (seg.glosses_he || [])
    .map((g, idx) => ({
      ...g,
      _glossId: `s${seg.seg_index}-g${idx}`,
      gs: Math.max(rStart, Math.min(rEnd, g.char_start)),
      ge: Math.max(rStart, Math.min(rEnd, g.char_end)),
    }))
    .filter((g) => g.ge > g.gs)
    .sort((a, b) => a.gs - b.gs);
  const glossSpans = [];
  let lastGlossEnd = rStart;
  for (const g of rawGlossSpans) {
    if (g.gs >= lastGlossEnd) {
      glossSpans.push(g);
      lastGlossEnd = g.ge;
    }
  }

  const rawTypoSpans = (seg.typos || [])
    .map((tp, idx) => ({
      ...tp,
      _typoId: `s${seg.seg_index}-tp${idx}`,
      ts: Math.max(rStart, Math.min(rEnd, tp.char_start)),
      te: Math.max(rStart, Math.min(rEnd, tp.char_end)),
    }))
    .filter((tp) => tp.te > tp.ts)
    .sort((a, b) => a.ts - b.ts);
  const typoSpans = [];
  let lastTypoEnd = rStart;
  for (const tp of rawTypoSpans) {
    if (tp.ts >= lastTypoEnd) {
      typoSpans.push(tp);
      lastTypoEnd = tp.te;
    }
  }

  const replaceAtStart = new Map();
  const closeInsertsMap = new Map();
  const afterSupInsertsMap = new Map();
  const activePunct = state.showPunct && Array.isArray(seg.editorial?.punct_edits) ? seg.editorial.punct_edits : [];
  for (const ed of activePunct) {
    const pos = ed.raw_pos;
    const repLen = ed.replace_len || 0;
    if (pos < rStart || pos + repLen > rEnd) continue;
    if (repLen > 0) {
      replaceAtStart.set(pos, { end: pos + repLen, text: ed.text });
    } else {
      const txt = ed.text || "";
      const isOpening = pos === rStart || /[\s,;:(]/.test(raw[pos - 1] || "");
      const isQuoteChar = /^[”’“‘׳]+$/.test(txt);
      if (!isOpening && isQuoteChar) {
        if (!closeInsertsMap.has(pos)) closeInsertsMap.set(pos, []);
        closeInsertsMap.get(pos).push(txt);
      } else {
        if (!afterSupInsertsMap.has(pos)) afterSupInsertsMap.set(pos, []);
        afterSupInsertsMap.get(pos).push(txt);
      }
    }
  }

  const boundSet = new Set([rStart, rEnd]);
  for (const nc of normCits) {
    boundSet.add(nc.cs);
    boundSet.add(nc.ce);
  }
  for (const nsr of normSelfRefs) {
    boundSet.add(nsr.cs);
    boundSet.add(nsr.ce);
  }
  for (const rt of rtSpans) {
    boundSet.add(rt.char_start);
    boundSet.add(rt.char_end);
  }
  for (const g of glossSpans) {
    boundSet.add(g.gs);
    boundSet.add(g.ge);
  }
  for (const tp of typoSpans) {
    boundSet.add(tp.ts);
    boundSet.add(tp.te);
  }
  for (const [rp, obj] of replaceAtStart.entries()) {
    boundSet.add(rp);
    boundSet.add(obj.end);
  }
  for (const pos of closeInsertsMap.keys()) boundSet.add(pos);
  for (const pos of afterSupInsertsMap.keys()) boundSet.add(pos);
  const bounds = [...boundSet].sort((a, b) => a - b);

  const resolveCitHref =
    typeof buildCitHref === "function"
      ? buildCitHref
      : (c, aIdx = 0) => `?footnote=${encodeURIComponent(c._num)}${aIdx > 0 ? `&anchor=${aIdx}` : ""}`;

  let html = "";
  const emitCloseInsertsAt = (pos) => {
    const arr = closeInsertsMap.get(pos);
    if (arr) html += esc(arr.join(""));
  };
  const emitAfterSupInsertsAt = (pos) => {
    const arr = afterSupInsertsMap.get(pos);
    if (arr) html += esc(arr.join(""));
  };
  const emitSupAt = (pos) => {
    if (!citEndMap.has(pos)) return;
    const rawList = citEndMap.get(pos);
    const seenCids = new Set();
    const entries = [];
    for (const entry of rawList) {
      if (seenCids.has(entry.cit.citation_id)) continue;
      seenCids.add(entry.cit.citation_id);
      entries.push(entry);
    }
    const supLinks = entries.map((entry) => {
      const c = entry.cit;
      const aIdx = entry.anchorIdx;
      const refTip = formatRefUi(c.sefaria_ref, c.display_ref_he);
      return `<a class="cit-sup" dir="ltr" href="${esc(resolveCitHref(c, aIdx))}" data-cit-id="${esc(c.citation_id)}" data-anchor-idx="${aIdx}" title="${esc(refTip)}">${c._num}</a>`;
    });
    if (supLinks.length > 1) {
      html += `<span class="cit-sup-group" dir="ltr">${supLinks.join('<span class="cit-sup-sep" aria-hidden="true">, </span>')}</span>`;
    } else if (supLinks.length === 1) {
      html += supLinks[0];
    }
  };

  emitCloseInsertsAt(rStart);
  emitSupAt(rStart);
  emitAfterSupInsertsAt(rStart);

  const seenTypoTab = new Set();
  const seenRtTab = new Set();
  const seenGlossTab = new Set();

  for (let k = 0; k < bounds.length - 1; k++) {
    const bStart = bounds[k];
    const bEnd = bounds[k + 1];
    if (bEnd <= bStart) continue;

    const rep = replaceAtStart.get(bStart);
    let innerHtml;
    if (rep && rep.end === bEnd) {
      innerHtml = esc(rep.text);
    } else {
      const pS = rawToPointedStart[bStart];
      const pE = rawToPointedStart[bEnd];
      innerHtml = esc(pointed.slice(pS, pE));
    }

    const activeCits = normCits.filter((nc) => nc.cs <= bStart && bEnd <= nc.ce);
    const activeSr = normSelfRefs.find((nsr) => nsr.cs <= bStart && bEnd <= nsr.ce);
    const inSelfRef = activeCits.length === 0 && Boolean(activeSr);

    const tp = typoSpans.find((tItem) => tItem.ts <= bStart && bEnd <= tItem.te);
    let addTypoTab = false;
    if (tp) {
      addTypoTab = !inSelfRef && !seenTypoTab.has(tp._typoId);
      if (addTypoTab) seenTypoTab.add(tp._typoId);
      const displaySugg = state.showNikud && tp.suggested_nikud ? tp.suggested_nikud : tp.suggested_he;
      const inlineCorrHtml =
        bEnd === tp.te
          ? `<span class="typo-inline-corr" aria-hidden="true">[צ״ל ${esc(displaySugg)}]</span>`
          : "";
      innerHtml = `<span class="text-typo"${addTypoTab ? ' tabindex="0"' : ""} title="" data-typo-id="${esc(tp._typoId)}" data-typo-orig="${esc(tp.original_he)}" data-typo-sugg="${esc(displaySugg)}" data-typo-note="${esc(tp.note_he || "")}">${innerHtml}${inlineCorrHtml}</span>`;
    }

    const rt = rtSpans.find((r) => r.char_start <= bStart && bEnd <= r.char_end);
    let addRtTab = false;
    if (rt) {
      addRtTab = !inSelfRef && !seenRtTab.has(rt._rtId) && (!tp || (!addTypoTab && rt.char_end <= tp.te));
      if (addTypoTab || addRtTab) seenRtTab.add(rt._rtId);
      const typoOverlapClass = tp ? " rt-has-typo" : "";
      const inlineExpHtml =
        bEnd === rt.char_end && rt.expanded_he
          ? `<span class="rt-inline-exp" aria-hidden="true">[${esc(rt.expanded_he)}]</span>`
          : "";
      innerHtml = `<span class="rt-abbr${typoOverlapClass}"${addRtTab ? ' tabindex="0"' : ""} title="" data-rt-id="${esc(rt._rtId)}" data-expanded="${esc(rt.expanded_he)}">${innerHtml}${inlineExpHtml}</span>`;
    }

    const gloss = glossSpans.find((g) => g.gs <= bStart && bEnd <= g.ge);
    if (gloss) {
      const addGlossTab =
        !inSelfRef &&
        !seenGlossTab.has(gloss._glossId) &&
        (!tp || (!addTypoTab && gloss.ge <= tp.te)) &&
        (!rt || (!addRtTab && gloss.ge <= rt.char_end));
      if (addTypoTab || addRtTab || addGlossTab) seenGlossTab.add(gloss._glossId);
      const overlapClass = `${rt ? " term-gloss-has-rt" : ""}${tp ? " term-gloss-has-typo" : ""}`;
      innerHtml = `<span class="term-gloss${overlapClass}"${addGlossTab ? ' tabindex="0"' : ""} title="" data-gloss-id="${esc(gloss._glossId)}" data-gloss-phrase="${esc(gloss.phrase_he)}" data-gloss="${esc(gloss.gloss_he)}">${innerHtml}</span>`;
    }

    if (activeCits.length > 0) {
      const primaryPair = activeCits
        .slice()
        .sort((a, b) => (a.ce - a.cs) - (b.ce - b.cs) || a.cit._num - b.cit._num)[0];
      const primaryCit = primaryPair.cit;
      const primaryAnchorIdx = primaryPair.anchorIdx;
      const allIds = activeCits.map((nc) => nc.cit.citation_id).join(" ");
      const tipText = activeCits
        .map((nc) => `${nc.cit._num}. ${formatRefUi(nc.cit.sefaria_ref, nc.cit.display_ref_he)}`)
        .join(" · ");
      const unconfClass =
        primaryCit.verification?.status === "unconfirmed_marked_circle"
          ? " cit-phrase-unconfirmed"
          : "";
      innerHtml = `<a class="cit-phrase${unconfClass}" href="${esc(resolveCitHref(primaryCit, primaryAnchorIdx))}" data-cit-id="${esc(primaryCit.citation_id)}" data-cit-ids="${esc(allIds)}" data-anchor-idx="${primaryAnchorIdx}" title="${esc(tipText)}">${innerHtml}</a>`;
    } else if (activeSr) {
      const sr = activeSr.sr;
      const targetToc = sr.target_maamar_id && state.tocById[sr.target_maamar_id] ? state.tocById[sr.target_maamar_id] : null;
      const srHref = router.buildUrl(
        getReaderBaseRoute({
          maamarId: state.currentMaamarId,
          seg: seg.seg_index,
          selfref: sr.self_ref_id,
          footnote: null,
          anchor: null,
          audit: null,
          parallel: null,
          kushya: state.highlightedKushyaId,
          revealed: serializeRevealedSet(state.kinyanRevealed),
        })
      );
      const srTip = targetToc ? `${targetToc.header_he} (${sr.display_ref_he})` : sr.display_ref_he;
      const badgeHtml = bEnd === activeSr.ce ? '<span class="self-ref-inline-badge" aria-hidden="true">↩</span>' : "";
      innerHtml = `<a class="self-ref-link" href="${esc(srHref)}" data-selfref-id="${esc(sr.self_ref_id)}" title="${esc(srTip)}">${innerHtml}${badgeHtml}</a>`;
    }

    html += innerHtml;
    emitCloseInsertsAt(bEnd);
    emitSupAt(bEnd);
    emitAfterSupInsertsAt(bEnd);
  }
  return html;
}

function streamLabelUi(targetWork) {
  const s = targetWork?.intellectual_stream || "";
  if (isEn()) return STREAM_LABELS_EN[s] || targetWork?.stream_label_he || s;
  return targetWork?.stream_label_he || STREAM_LABELS_HE[s] || s;
}

function courtLabelUi(courtId) {
  if (!courtId) return "";
  if (isEn()) return COURT_LABELS_EN[courtId] || courtId;
  return COURT_LABELS_HE[courtId] || courtId;
}

function renderSegGlossesHtml(seg, dict, dirAttr) {
  const glosses = Array.isArray(seg.glosses_he) ? seg.glosses_he : [];
  if (!glosses.length) return "";
  return `
    <div class="seg-glosses-strip" dir="rtl">
      <span class="seg-glosses-label" ${dirAttr}>${esc(dict.glossesStripLabel)}</span>
      ${glosses
        .map(
          (g, idx) =>
            `<span class="seg-gloss-chip" tabindex="0" data-gloss-id="s${seg.seg_index}-g${idx}"><strong>${esc(g.phrase_he)}</strong> — ${esc(g.gloss_he)}</span>`
        )
        .join("")}
    </div>
  `;
}

function renderAyenOdStripHtml(segTier2Pars, maamar, dict, dirAttr) {
  if (!segTier2Pars || !segTier2Pars.length) return "";
  return `
    <div class="ayen-od-strip no-print" ${dirAttr}>
      <span class="ayen-od-label" ${dirAttr}>${esc(dict.ayenOdLabel)}</span>
      <div class="ayen-od-pills">
        ${segTier2Pars
          .map((p) => {
            const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
            const streamKey = p.target_work?.intellectual_stream || "kabbalah_rishonim";
            const parHref = router.buildUrl(
              getReaderBaseRoute({
                maamarId: maamar.maamar_id,
                seg: p.seg_index,
                sub: null,
                footnote: null,
                audit: null,
                parallel: p.parallel_id,
                kushya: state.highlightedKushyaId,
                revealed: serializeRevealedSet(state.kinyanRevealed),
              })
            );
            const tip = p.one_line_note_he ? `${streamLabelUi(p.target_work)}: ${p.one_line_note_he}` : streamLabelUi(p.target_work);
            return `
              <a class="ayen-od-pill stream-${esc(streamKey)}" href="${esc(parHref)}" data-par-id="${esc(p.parallel_id)}" title="${esc(tip)}" ${dirAttr}>
                <span class="ayen-od-dot stream-${esc(streamKey)}" aria-hidden="true"></span>
                <bdi dir="rtl">${esc(pRefUi)}</bdi>
              </a>
            `;
          })
          .join("")}
      </div>
    </div>
  `;
}

function renderLabeledHebrewCard(cardClass, labelText, hebrewBodyHtml) {
  if (isEn()) {
    return `
      <div class="${cardClass}">
        <div class="card-label-head" dir="ltr">${esc(labelText)}</div>
        <div dir="rtl">${hebrewBodyHtml}</div>
      </div>
    `;
  }
  return `
    <div class="${cardClass}" dir="rtl">
      <span class="card-inline-label" dir="rtl">${esc(labelText)}</span>
      <span>${hebrewBodyHtml}</span>
    </div>
  `;
}

function findChainTargetHref(node) {
  const m = state.currentMaamar;
  if (!m || !node?.citation_id) return null;
  const targetCit = getNumberedCitations(m).find((x) => x.citation_id === node.citation_id);
  if (!targetCit) return null;
  return router.buildUrl(
    getReaderBaseRoute({
      maamarId: m.maamar_id,
      seg: targetCit.seg_index,
      sub: findSubSegForCitation(m, targetCit),
      footnote: String(targetCit._num),
      audit: null,
      kushya: state.highlightedKushyaId,
      revealed: serializeRevealedSet(state.kinyanRevealed),
    })
  );
}

function renderChainChipsHtml(cit, dict, dirAttr, interactive = true) {
  const via = Array.isArray(cit?.cited_via) ? cit.cited_via : [];
  const children = Array.isArray(cit?.chain_children) ? cit.chain_children : [];
  if (!via.length && !children.length) return "";

  const renderNodeList = (lbl, nodes) => {
    if (!nodes.length) return "";
    const chips = nodes
      .map((n) => {
        const unavail = n.source_text_available === false || n.source_provider === "unavailable";
        const refTxt = formatRefUi(n.sefaria_ref, n.display_he);
        const label = `${unavail ? "○ " : ""}${refTxt}`;
        const cls = `chain-chip${unavail ? " unavailable" : ""}`;
        const titleAttr = unavail ? ` title="${esc(dict.unavailableIntermediaryHint)}"` : "";
        if (interactive) {
          const href = findChainTargetHref(n);
          if (href) {
            return `<a class="${cls}" href="${esc(href)}" dir="auto"${titleAttr}>${esc(label)}</a>`;
          }
        }
        return `<span class="${cls}" dir="auto"${titleAttr}>${esc(label)}</span>`;
      })
      .join("");
    return `<div class="citation-chain-bar" ${dirAttr}><span class="chain-role-lbl">${esc(lbl)}</span>${chips}</div>`;
  };

  return `${renderNodeList(dict.citedViaLabel, via)}${renderNodeList(dict.chainChildrenLabel, children)}`;
}

function renderLineageTriadHtml(maamarId, dict, dirAttr) {
  const triad = (state.graph?.lineage_triads || []).find((tr) => tr.maamar_id === maamarId);
  if (!triad) return "";
  const rootTxt = (triad.root_nodes || [])
    .slice(0, 2)
    .map((n) => seferTitleUi(n.target_sefer_he))
    .join(" · ");
  const avneiNodes = triad.avnei_nezer_nodes || [];
  const anyUnavail = avneiNodes.length > 0 && avneiNodes.every((n) => n.source_text_available === false);
  const avneiTxt = avneiNodes
    .slice(0, 2)
    .map((n) => `${n.source_text_available === false ? "○ " : ""}${formatRefUi(n.sefaria_ref, n.display_ref_he)}`)
    .join(" · ");
  const arrow = isEn() ? "→" : "←";
  return `
    <div class="triad-diagram" ${dirAttr}>
      <div class="triad-diagram-title" ${dirAttr}>${esc(dict.lineageTriadHeading)}</div>
      <div class="triad-flow" ${dirAttr}>
        <div class="triad-tier-box" ${dirAttr}>
          <div style="font-size:0.72rem;color:var(--ink-muted);">${esc(dict.triadRootLabel)}</div>
          <strong dir="rtl">${esc(rootTxt)}</strong>
        </div>
        <span class="triad-arrow">${arrow}</span>
        <div class="triad-tier-box${anyUnavail ? " is-unavailable" : ""}" ${dirAttr}>
          <div style="font-size:0.72rem;color:var(--ink-muted);">${esc(dict.triadAvneiNezerLabel)}</div>
          <strong dir="rtl">${esc(avneiTxt)}</strong>
        </div>
        <span class="triad-arrow">${arrow}</span>
        <div class="triad-tier-box is-target" ${dirAttr}>
          <div style="font-size:0.72rem;color:var(--ink-muted);">${esc(dict.triadTargetLabel)}</div>
          <strong dir="rtl">${esc(triad.title_he)}</strong>
        </div>
      </div>
    </div>
  `;
}

function renderSeferSheet() {
  const m = state.currentMaamar;
  if (!m) return;
  hideRtPopover();
  const dict = t();
  const dirAttr = uiDirAttr();
  const roleMap = ROLE_LABELS[state.uiLang] || ROLE_LABELS.he;
  const relMap = REL_LABELS[state.uiLang] || REL_LABELS.he;
  const tocEntry = state.tocById[m.maamar_id] || {};
  const sheet = document.getElementById("sefer-sheet");

  const numberedCits = getNumberedCitations(m);
  const citsBySeg = {};
  for (const c of numberedCits) {
    if (!citsBySeg[c.seg_index]) citsBySeg[c.seg_index] = [];
    citsBySeg[c.seg_index].push(c);
  }

  const allPars = m.parallels || [];
  const tier1Pars = allPars.filter((p) => (p.tier || "iyun") === "iyun");
  const tier2Pars = allPars.filter((p) => p.tier === "ayen_od");
  const tier2BySeg = {};
  for (const p of tier2Pars) {
    const k = p.seg_index || 1;
    if (!tier2BySeg[k]) tier2BySeg[k] = [];
    tier2BySeg[k].push(p);
  }

  const selfRefsBySeg = {};
  for (const sr of m.self_refs || []) {
    if (!selfRefsBySeg[sr.seg_index]) selfRefsBySeg[sr.seg_index] = [];
    selfRefsBySeg[sr.seg_index].push(sr);
  }

  const buildCitHref = (c, explicitSubIdx = null, anchorIdx = 0) =>
    router.buildUrl(
      getReaderBaseRoute({
        maamarId: m.maamar_id,
        seg: c.seg_index,
        sub: explicitSubIdx ?? findSubSegForCitation(m, c),
        footnote: String(c._num),
        anchor: anchorIdx > 0 ? anchorIdx : null,
        audit: null,
        parallel: null,
        selfref: null,
        kushya: state.highlightedKushyaId,
        revealed: serializeRevealedSet(state.kinyanRevealed),
      })
    );

  const activeKushya = (m.mavo.kushyos || []).find((k) => k.kushya_id === state.highlightedKushyaId);
  const kushyaSeg = activeKushya ? activeKushya.raised_in_seg : null;
  const tirutzSegs = new Set(activeKushya ? activeKushya.resolved_in_segs : []);

  const isKinyan = state.studyMode === "kinyan";
  const mavoVeiled = isKinyan && !state.kinyanRevealed.has("mavo");

  const openingRefUi = formatRefUi(m.mavo.opening_anchor.sefaria_ref, m.mavo.opening_anchor.display_ref_he);
  const bridge = m.mavo.core_yesod?.halacha_to_chassidus_bridge;

  const mavoHtml = `
    <section class="mavo-box" aria-label="${esc(dict.mavoTitle)}">
      <div class="mavo-box-header" ${dirAttr}>
        <span class="mavo-box-title" ${dirAttr}>${esc(dict.mavoTitle)}</span>
        <a class="mavo-anchor-btn ext-link" ${dirAttr} href="${esc(m.mavo.opening_anchor.sefaria_url)}" target="_blank" rel="noopener">
          ${esc(dict.mavoOpeningAnchor(openingRefUi))}
        </a>
      </div>
      ${
        mavoVeiled
          ? `
            <div class="kinyan-veil-box" ${dirAttr}>
              <div ${dirAttr} style="margin-bottom:0.5rem;font-family:var(--font-biur);">
                ${dict.kinyanVeilPrompt}
              </div>
              <button type="button" class="kinyan-reveal-btn" ${dirAttr} data-reveal="mavo">${esc(dict.kinyanRevealMavo)}</button>
            </div>
          `
          : `
            <p class="mavo-summary-text" dir="rtl">${esc(m.mavo.summary_he)}</p>
            <div class="mahalach-grid">
              ${
                (m.mavo.kushyos || []).length
                  ? `
                <div class="kushya-rail">
                  ${m.mavo.kushyos
                    .map((k, kIdx) => {
                      const badgeLbl = isEn() ? `Question ${kIdx + 1}` : k.label_he;
                      const jumpLbl = dict.kushyaJumpHint(
                        intToGematria(k.raised_in_seg),
                        k.resolved_in_segs.map(intToGematria).join(", "),
                        k.raised_in_seg,
                        k.resolved_in_segs.join(", ")
                      );
                      const isActiveKushya = k.kushya_id === state.highlightedKushyaId;
                      const targetSeg = k.resolved_in_segs?.[0] || k.raised_in_seg || state.currentSegIndex;
                      const kushyaHref = router.buildUrl(
                        getReaderBaseRoute({
                          maamarId: m.maamar_id,
                          seg: isActiveKushya ? state.currentSegIndex : targetSeg,
                          sub: isActiveKushya ? state.currentSubSegIndex : null,
                          kushya: isActiveKushya ? null : k.kushya_id,
                          revealed: serializeRevealedSet(state.kinyanRevealed),
                        })
                      );
                      return `
                        <a class="kushya-card${isActiveKushya ? " active" : ""}" href="${esc(kushyaHref)}" data-kid="${esc(k.kushya_id)}"${isActiveKushya ? ' aria-current="true"' : ""} title="${esc(dict.kushyaCardTitle)}">
                          <span class="kushya-badge" ${dirAttr}>${esc(badgeLbl)}</span>
                          <span class="kushya-text" dir="rtl">${esc(k.question_he)}</span>
                          <span class="kushya-jump-hint" ${dirAttr}>${esc(jumpLbl)}</span>
                        </a>
                      `;
                    })
                    .join("")}
                </div>`
                  : ""
              }
              ${renderLabeledHebrewCard("yesod-card", dict.coreYesodLabel, esc(m.mavo.core_yesod.statement_he))}
              ${
                bridge
                  ? renderLabeledHebrewCard(
                      "bridge-card",
                      dict.halachaBridgeLabel,
                      `<strong>${esc(bridge.halachic_topic_he)} (${esc(bridge.source_ref_he)}):</strong> ${esc(bridge.conceptual_translation_he)}`
                    )
                  : ""
              }
              ${renderLabeledHebrewCard("avodah-card", dict.avodahTakeawayLabel, esc(m.mavo.avodah_takeaway_he))}
            </div>
          `
      }
    </section>
  `;

  const segmentsHtml = m.segments
    .map((seg) => {
      const sIdx = seg.seg_index;
      const isYearHdr = seg.discourse_role === "year_header" && seg.source_raw.length < 40;
      const hlClass =
        sIdx === kushyaSeg
          ? "highlighted-kushya"
          : tirutzSegs.has(sIdx)
          ? "highlighted-tirutz"
          : "";
      const segCits = citsBySeg[sIdx] || [];
      const segSelfRefs = selfRefsBySeg[sIdx] || [];
      const segTier2 = tier2BySeg[sIdx] || [];
      const subSegs =
        !isYearHdr && state.showPunct && Array.isArray(seg.editorial?.sub_segments) && seg.editorial.sub_segments.length >= 2
          ? seg.editorial.sub_segments
          : null;
      const segNumDisplay = isEn() ? `Seg. ${sIdx}` : intToGematria(sIdx);
      const segGematriaDisplay = intToGematria(sIdx);
      const opened = state.studyMode === "elucidated" || state.kinyanRevealed.has(`seg-${sIdx}`);
      const marginVisClass = opened ? "" : " margin-hidden";

      let bodyHtml = "";
      if (subSegs) {
        bodyHtml = `<div class="sub-segments-list">${subSegs
          .map((sub) => {
            const subCits = segCits.filter((c) => {
              const allSpans = [c.source_anchor, ...(Array.isArray(c.extra_anchors) ? c.extra_anchors : [])].filter(Boolean);
              return allSpans.some((a) => a.char_start >= sub.raw_start && a.char_end <= sub.raw_end);
            });
            const subSelfRefs = segSelfRefs.filter(
              (sr) => sr.source_anchor?.char_start >= sub.raw_start && sr.source_anchor?.char_end <= sub.raw_end
            );
            const subMakorHtml = renderAnnotatedMakorHtml(
              seg,
              subCits,
              sub.raw_start,
              sub.raw_end,
              (c, aIdx = 0) => buildCitHref(c, sub.sub_index, aIdx),
              subSelfRefs
            );
            const isActiveSub = state.currentSegIndex === sIdx && state.currentSubSegIndex === sub.sub_index;
            const marginText = (sub.step_he || seg.step_he || "").trim();
            return `
              <div id="seg-${sIdx}-${sub.sub_index}" class="sub-segment-block${isActiveSub ? " is-active-seg" : ""}" data-seg="${sIdx}" data-sub="${sub.sub_index}">
                <div class="para-with-margin${marginVisClass}" dir="rtl">
                  <div class="para-main-col">
                    <p class="makor-passage" dir="rtl">${subMakorHtml}</p>
                  </div>
                  ${
                    marginText
                      ? `<aside class="para-margin-gloss" dir="rtl"><span class="margin-step-text">${esc(marginText)}</span></aside>`
                      : ""
                  }
                </div>
              </div>
            `;
          })
          .join("")}</div>`;
      } else {
        const makorHtml = renderAnnotatedMakorHtml(
          seg,
          segCits,
          0,
          seg.source_raw.length,
          (c, aIdx = 0) => buildCitHref(c, null, aIdx),
          segSelfRefs
        );
        const marginText = !isYearHdr ? (seg.step_he || "").trim() : "";
        bodyHtml = `
          <div class="para-with-margin${isYearHdr || !opened ? " margin-hidden" : ""}" dir="rtl">
            <div class="para-main-col">
              <p class="makor-passage" dir="rtl">${makorHtml}</p>
            </div>
            ${
              marginText
                ? `<aside class="para-margin-gloss" dir="rtl"><span class="margin-step-text">${esc(marginText)}</span></aside>`
                : ""
            }
          </div>
        `;
      }

      if (!isYearHdr) {
        if (state.studyMode === "kinyan" && seg.kinyan_prompt_he) {
          bodyHtml =
            (opened
              ? renderLabeledHebrewCard("kinyan-prompt-banner", dict.kinyanSegPromptPrefix, esc(seg.kinyan_prompt_he)) + bodyHtml
              : bodyHtml + renderLabeledHebrewCard("kinyan-prompt-banner", dict.kinyanSegPromptPrefix, esc(seg.kinyan_prompt_he)));
        }
        if (opened) {
          bodyHtml += renderSegGlossesHtml(seg, dict, dirAttr);
        } else if (seg.step_he || seg.glosses_he?.length || (subSegs && subSegs.some((x) => x.step_he))) {
          const revealBtnLbl = state.studyMode === "kinyan" ? dict.revealSegBiur : dict.openSegBiur;
          const revealBtnStyle = state.studyMode === "kinyan" ? "" : ' style="font-size:0.72rem;padding:0.2rem 0.55rem;"';
          bodyHtml += `<div class="no-print" ${dirAttr} style="margin-top:0.45rem;"><button type="button" class="subtle-btn" ${dirAttr}${revealBtnStyle} data-reveal="seg-${sIdx}">${esc(revealBtnLbl)}</button></div>`;
        }
        if (segTier2.length) {
          bodyHtml += renderAyenOdStripHtml(segTier2, m, dict, dirAttr);
        }
      }

      const isBookmarked = !isYearHdr && isSegmentBookmarked(m.maamar_id, sIdx, null);
      const segMistakeCount = !isYearHdr ? getSegmentMistakeCount(m.maamar_id, sIdx) : 0;
      const segNote = !isYearHdr ? getSegmentNote(m.maamar_id, sIdx) : null;
      const isNoteOpen = !isYearHdr && state.openNoteSegs.has(`${m.maamar_id}:${sIdx}`);
      const segHighlights = !isYearHdr ? getSegmentHighlights(m.maamar_id, sIdx) : [];

      let personalHtml = "";
      if (!isYearHdr && segHighlights.length) {
        personalHtml += `<div class="seg-highlights-strip no-print" dir="rtl">${segHighlights
          .map(
            (h) =>
              `<span class="seg-highlight-chip">“${esc(h.text)}”<button type="button" class="seg-highlight-del" data-del-highlight-seg="${sIdx}" data-highlight-text="${esc(h.text)}" title="${esc(dict.deleteBtn)}">✕</button></span>`
          )
          .join("")}</div>`;
      }
      if (!isYearHdr && (isNoteOpen || segNote)) {
        personalHtml += `
          <div class="seg-personal-note-box" data-note-seg="${sIdx}" ${dirAttr}>
            <div class="seg-personal-note-header" ${dirAttr}>
              <span>📝 ${esc(dict.personalNoteTitle)}</span>
              ${
                !isNoteOpen && segNote
                  ? `<button type="button" class="seg-tool-btn" data-toggle-note-seg="${sIdx}">${esc(isEn() ? "Edit" : "ערוך")}</button>`
                  : ""
              }
            </div>
            ${
              isNoteOpen
                ? `
              <textarea class="seg-personal-note-textarea" dir="rtl" data-note-input-seg="${sIdx}" placeholder="${esc(dict.personalNotePlaceholder)}">${esc(segNote?.text || "")}</textarea>
              <div class="seg-personal-note-actions">
                ${segNote ? `<button type="button" class="subtle-btn" data-delete-note-seg="${sIdx}">${esc(dict.deleteBtn)}</button>` : ""}
                <button type="button" class="subtle-btn" data-cancel-note-seg="${sIdx}">${esc(dict.cancelBtn)}</button>
                <button type="button" class="kinyan-reveal-btn" data-save-note-seg="${sIdx}">${esc(dict.saveBtn)}</button>
              </div>
            `
                : `<div class="seg-personal-note-saved" dir="rtl">${esc(segNote.text)}</div>`
            }
          </div>
        `;
      }

      const isActiveSeg = state.currentSegIndex === sIdx && !state.currentSubSegIndex;
      const segHref = router.buildUrl(
        getReaderBaseRoute({
          maamarId: m.maamar_id,
          seg: sIdx,
          sub: null,
          kushya: state.highlightedKushyaId,
          revealed: serializeRevealedSet(state.kinyanRevealed),
        })
      );
      return `
        <div id="seg-${sIdx}" data-seg="${sIdx}" class="segment-block ${isYearHdr ? "is-year-header" : ""} ${hlClass}${isActiveSeg ? " is-active-seg" : ""}"${isYearHdr ? "" : ` role="region" aria-label="${esc(isEn() ? `Segment ${sIdx}` : `אות ${segGematriaDisplay}`)}"`}>
          ${
            isYearHdr
              ? ""
              : `
            <div class="segment-gutter" ${dirAttr}>
              <a class="seg-num-pill" ${dirAttr} href="${esc(segHref)}" title="${esc(dict.segPermalinkTitle(segGematriaDisplay, sIdx))}">
                <span class="seg-gematria" ${dirAttr}>${esc(segNumDisplay)}</span>
                <span class="seg-role-tag" ${dirAttr}>${esc(roleMap[seg.discourse_role] || seg.discourse_role)}</span>
              </a>
              <div class="seg-gutter-tools no-print" ${dirAttr}>
                <button type="button" class="seg-tool-btn${isBookmarked ? " active" : ""}" data-bookmark-seg="${sIdx}" aria-pressed="${isBookmarked}" title="${esc(dict.bookmarkBtn)}" aria-label="${esc(dict.bookmarkBtn)}">🔖</button>
                <button type="button" class="seg-tool-btn${segNote || isNoteOpen ? " active" : ""}" data-toggle-note-seg="${sIdx}" title="${esc(dict.personalNoteBtn)}" aria-label="${esc(dict.personalNoteBtn)}">📝</button>
                <button type="button" class="seg-tool-btn" data-copy-seg="${sIdx}" title="${esc(dict.copyWithCitBtn)}" aria-label="${esc(dict.copyWithCitBtn)}">📋</button>
                <button type="button" class="seg-tool-btn${segMistakeCount ? " active" : ""}" data-report-seg="${sIdx}" title="${esc(dict.reportMistakeSegBtn)}" aria-label="${esc(dict.reportMistakeSegBtn)}">🚩</button>
              </div>
              <a class="ext-link no-print" ${dirAttr} style="font-size:0.7rem;" href="https://www.sefaria.org/${esc(seg.sefaria_segment_ref.replace(/ /g, "_").replace(/:/g, "."))}" target="_blank" rel="noopener" title="${esc(dict.sefariaSegTitle)}">${esc(dict.sefariaSegLink)}</a>
            </div>
          `
          }
          ${bodyHtml}
          ${personalHtml}
        </div>
      `;
    })
    .join("");

  const hearotHtml = numberedCits.length
    ? `
      <section class="hearot-section" aria-label="${esc(dict.hearotHeading)}">
        <div class="sefer-divider-heading" ${dirAttr}>${esc(dict.hearotHeading)}</div>
        <div class="hearot-two-col">
          ${numberedCits
            .map((c) => {
              const isUnconf = isSourceTextUnavailable(c);
              const refUi = formatRefUi(c.sefaria_ref, c.display_ref_he);
              const prov = c.source_provider || "sefaria";
              const provTag =
                !isUnconf && prov !== "sefaria"
                  ? `<span class="heara-provider-tag" ${dirAttr}>${esc(providerLabelUi(prov))}</span>`
                  : "";
              const snipText = isUnconf ? (c.source_anchor?.exact_text || "").trim() : (c.canonical_excerpt_he || "").trim();
              const snipRow = isUnconf
                ? `
                  <div class="heara-unavail-hint" ${dirAttr}>${esc(dict.hearaUnavailableHint)}</div>
                  ${snipText ? `<div dir="rtl" style="font-family:var(--font-makor);color:var(--ink-muted);font-size:0.84rem;margin-top:0.15rem;">”${esc(snipText.slice(0, 115))}${snipText.length > 115 ? "..." : ""}“</div>` : ""}
                `
                : `
                  <div dir="rtl" style="font-family:var(--font-makor);color:var(--ink-muted);font-size:0.86rem;margin-top:0.15rem;">
                    ”${esc(snipText.slice(0, 115))}${snipText.length > 115 ? "..." : ""}“
                  </div>
                `;
              return `
                <a class="heara-item" href="${esc(buildCitHref(c))}" data-cit-id="${esc(c.citation_id)}">
                  <div ${dirAttr} style="display:flex;align-items:baseline;gap:0.35rem;flex-wrap:wrap;">
                    <span class="heara-num" dir="ltr">${c._num}.</span>
                    <span class="heara-ref" dir="rtl">${esc(refUi)}</span>
                    ${
                      isUnconf
                        ? `<span class="badge-unconfirmed" ${dirAttr} title="${esc(dict.badgeUnconfirmedTitle)}">${esc(dict.badgeUnconfirmed)}</span>`
                        : `<span class="badge-verified" dir="ltr" title="${esc(dict.badgeVerifiedTitle)}">✓</span>${provTag}`
                    }
                  </div>
                  ${snipRow}
                  ${
                    c.attribution_note_he
                      ? `<div style="color:var(--brand-navy);font-size:0.8rem;margin-top:0.25rem;">
                           <span ${dirAttr} style="font-weight:700;">${esc(dict.identifiedSourcePrefix)}</span>
                           <bdi dir="rtl">${esc(c.attribution_note_he)}</bdi>
                         </div>`
                      : ""
                  }
                  ${
                    c.diyuk_check?.has_verbal_diyuk
                      ? `<div ${dirAttr} style="margin-top:0.25rem;display:flex;gap:0.35rem;flex-wrap:wrap;align-items:center;">
                           <span class="diyuk-badge${c.diyuk_check.diyuk_phrase_in_sefaria ? " is-verified" : ""}" dir="rtl">${c.diyuk_check.diyuk_phrase_in_sefaria ? "✓ " : "⚠ "}${esc(dict.verbalDiyukBadge(c.diyuk_check.diyuk_phrase_he || ""))}</span>
                         </div>`
                      : ""
                  }
                  ${
                    (c.cited_via?.length || c.chain_children?.length)
                      ? renderChainChipsHtml(c, dict, dirAttr, false)
                      : ""
                  }
                  ${
                    c.diyuk_check?.girsa_variant_note_he
                      ? `<div style="color:var(--brand-gold);font-size:0.8rem;margin-top:0.25rem;">
                           <span ${dirAttr} style="font-weight:700;">${esc(dict.girsaNotePrefix)}</span>
                           <bdi dir="rtl">${esc(c.diyuk_check.girsa_variant_note_he)}</bdi>
                         </div>`
                      : ""
                  }
                </a>
              `;
            })
            .join("")}
        </div>
      </section>
    `
    : "";

  const tier1Streams = [];
  const seenIyunStreams = new Set();
  const tier1Courts = [];
  const seenIyunCourts = new Set();
  for (const p of tier1Pars) {
    const sk = p.target_work?.intellectual_stream;
    if (sk && !seenIyunStreams.has(sk)) {
      seenIyunStreams.add(sk);
      tier1Streams.push([sk, streamLabelUi(p.target_work)]);
    }
    const ck = p.target_work?.court_id;
    if (ck && !seenIyunCourts.has(ck)) {
      seenIyunCourts.add(ck);
      tier1Courts.push([ck, courtLabelUi(ck)]);
    }
  }
  const activeStreamFilter =
    state.iyunStreamFilter === "all" || seenIyunStreams.has(state.iyunStreamFilter)
      ? state.iyunStreamFilter
      : "all";
  const activeCourtFilter =
    state.iyunCourtFilter === "all" || seenIyunCourts.has(state.iyunCourtFilter)
      ? state.iyunCourtFilter
      : "all";

  const lineageTriadHtml = renderLineageTriadHtml(m.maamar_id, dict, dirAttr);

  const iyunimHtml = tier1Pars.length
    ? `
      <section class="iyunim-box" aria-label="${esc(dict.iyunimHeading)}">
        <div class="iyunim-box-header" ${dirAttr}>
          <span>${esc(dict.iyunimHeading)}</span>
          ${
            tier1Streams.length >= 2
              ? `
            <div class="iyun-stream-filters no-print" ${dirAttr}>
              <button type="button" class="iyun-filter-btn${activeStreamFilter === "all" ? " active" : ""}" data-iyun-stream="all" aria-pressed="${activeStreamFilter === "all"}" ${dirAttr}>${esc(dict.iyunFilterAll)} (${tier1Pars.length})</button>
              ${tier1Streams
                .map(
                  ([sk, slbl]) =>
                    `<button type="button" class="iyun-filter-btn stream-${esc(sk)}${activeStreamFilter === sk ? " active" : ""}" data-iyun-stream="${esc(sk)}" aria-pressed="${activeStreamFilter === sk}" ${dirAttr}>${esc(slbl)}</button>`
                )
                .join("")}
            </div>
          `
              : ""
          }
          ${
            tier1Courts.length >= 2
              ? `
            <div class="iyun-court-filters no-print" ${dirAttr}>
              <button type="button" class="iyun-filter-btn iyun-court-btn${activeCourtFilter === "all" ? " active" : ""}" data-iyun-court="all" aria-pressed="${activeCourtFilter === "all"}" ${dirAttr}>${esc(dict.iyunCourtAll)}</button>
              ${tier1Courts
                .map(
                  ([ck, clbl]) =>
                    `<button type="button" class="iyun-filter-btn iyun-court-btn${activeCourtFilter === ck ? " active" : ""}" data-iyun-court="${esc(ck)}" aria-pressed="${activeCourtFilter === ck}" ${dirAttr}>${esc(clbl)}</button>`
                )
                .join("")}
            </div>
          `
              : ""
          }
        </div>
        ${lineageTriadHtml}
        ${tier1Pars
          .map((p) => {
            const streamKey = p.target_work?.intellectual_stream || "kabbalah_rishonim";
            const streamLbl = streamLabelUi(p.target_work);
            const courtId = p.target_work?.court_id || "";
            const isOral = p.target_work?.reliability === "oral_tradition";
            const pRefUi = formatRefUi(p.sefaria_ref, p.display_ref_he);
            const authorUi = authorNameUi(p.target_work.author_he);
            const seferUi = seferTitleUi(p.target_work.sefer_he);
            const extHref = safeHttpUrl(p.sefaria_url) || safeHttpUrl(p.source_url);
            const openLbl = p.source_provider && p.source_provider !== "sefaria"
              ? dict.openExternalSource
              : dict.openSeferInSefaria(seferUi);
            const targetMid = p.target_maamar_id && state.tocById[p.target_maamar_id] ? p.target_maamar_id : null;
            const internalHref = targetMid ? buildMaamarUrl(targetMid) : "";
            const auditId = p.audit_id || p.verification.audit_id;
            const auditHref = router.buildUrl(
              getReaderBaseRoute({
                maamarId: m.maamar_id,
                seg: state.currentSegIndex,
                sub: state.currentSubSegIndex,
                audit: auditId,
                footnote: null,
                parallel: null,
                kushya: state.highlightedKushyaId,
                revealed: serializeRevealedSet(state.kinyanRevealed),
              })
            );
            const hiddenByFilter =
              (activeStreamFilter !== "all" && streamKey !== activeStreamFilter) ||
              (activeCourtFilter !== "all" && courtId !== activeCourtFilter);
            return `
              <div class="iyun-card${hiddenByFilter ? " hidden" : ""}" data-stream="${esc(streamKey)}"${courtId ? ` data-court="${esc(courtId)}"` : ""}>
                <div class="iyun-meta-row" ${dirAttr}>
                  <div ${dirAttr}>
                    <strong dir="rtl" style="font-family:var(--font-makor);font-size:1.08rem;">${esc(pRefUi)}</strong>
                    <span ${dirAttr} style="color:var(--ink-muted);font-size:0.82rem;margin-inline-start:0.4rem;">(${esc(authorUi)})</span>
                  </div>
                  <div ${dirAttr} style="display:flex;gap:0.4rem;align-items:center;flex-wrap:wrap;">
                    <span class="stream-pill stream-${esc(streamKey)}" ${dirAttr}>${esc(streamLbl)}</span>
                    ${courtId ? `<span class="court-pill" ${dirAttr}>${esc(courtLabelUi(courtId))}</span>` : ""}
                    ${isOral ? `<span class="oral-tradition-badge" ${dirAttr}>${esc(dict.oralTraditionBadge)}</span>` : ""}
                    <span class="seg-role-tag" ${dirAttr}>${esc(relMap[p.relationship_type] || p.relationship_type)}</span>
                    ${
                      p.explicit_author_self_ref
                        ? `<span class="self-ref-badge" ${dirAttr}>${esc(dict.explicitSelfRefBadge)}${p.self_ref_cue_he ? ` · “${esc(p.self_ref_cue_he)}”` : ""}</span>`
                        : ""
                    }
                  </div>
                </div>
                ${
                  Array.isArray(p.shared_anchors) && p.shared_anchors.length
                    ? `<div class="citation-chain-bar" ${dirAttr}>
                         <span class="chain-role-lbl">${esc(dict.sharedAnchorsPrefix)}</span>
                         ${p.shared_anchors.map((sa) => `<span class="chain-chip" dir="ltr">${esc(sa)}</span>`).join("")}
                       </div>`
                    : ""
                }
                ${
                  p.guiding_question_he
                    ? isEn()
                      ? `<div class="iyun-question"><div class="card-label-head" dir="ltr">${esc(dict.guidingQuestionPrefix)}</div><div dir="rtl">${esc(p.guiding_question_he)}</div></div>`
                      : `<div class="iyun-question" dir="rtl">${esc(dict.guidingQuestionPrefix)} ${esc(p.guiding_question_he)}</div>`
                    : ""
                }
                <blockquote class="iyun-quote" dir="rtl">”${esc(p.target_excerpt_he)}“</blockquote>
                ${renderSourceLicenseBar(p, true)}
                <p class="iyun-body" dir="rtl">
                  <strong class="biur-dh-bold">${esc(p.dibur_hamatchil_he)} — </strong>${esc(p.footnote_he)}
                </p>
                <div class="iyun-actions no-print" ${dirAttr}>
                  ${internalHref ? `<a class="kinyan-reveal-btn" style="padding:0.2rem 0.6rem;font-size:0.74rem;text-decoration:none;" ${dirAttr} href="${esc(internalHref)}" data-nav-mid="${esc(targetMid)}">${esc(dict.openInternalMaamar)}</a>` : ""}
                  ${extHref ? `<a class="ext-link" ${dirAttr} href="${esc(extHref)}" target="_blank" rel="noopener">${esc(openLbl)}</a><span>·</span>` : ""}
                  <a class="subtle-btn" ${dirAttr} style="font-size:0.72rem;padding:0.18rem 0.5rem;" href="${esc(auditHref)}" data-par-audit="${esc(auditId)}">
                    ${esc(dict.blindReportBtn(p.verification.blind_scores.total))}
                  </a>
                  <button type="button" class="subtle-btn" ${dirAttr} style="font-size:0.72rem;padding:0.18rem 0.5rem;" data-report-parallel="${esc(p.parallel_id)}">
                    ${esc(dict.reportMistakeItemBtn)}
                  </button>
                </div>
              </div>
            `;
          })
          .join("")}
      </section>
    `
    : "";

  const curIdx = state.flatTocList.findIndex((x) => x.maamar_id === m.maamar_id);
  const prevM = curIdx > 0 ? state.flatTocList[curIdx - 1] : null;
  const nextM = curIdx >= 0 && curIdx < state.flatTocList.length - 1 ? state.flatTocList[curIdx + 1] : null;

  const memberThemes = (m.theme_memberships || [])
    .map((tm) => {
      const fullT = (state.themes?.themes || []).find((th) => th.theme_id === tm.theme_id);
      return fullT ? { ...tm, fullT } : null;
    })
    .filter(Boolean);

  const themesStripHtml = memberThemes.length
    ? `
      <div style="margin-top:1.75rem;">
        <div class="sefer-divider-heading" ${dirAttr}>${esc(dict.relatedThemesHeading)}</div>
        <div class="locus-chips">
          ${memberThemes
            .map(
              ({ fullT, distinctive_contribution_he }) => `
            <a class="locus-chip" dir="rtl" href="${esc(buildThemesUrl(fullT.theme_id))}" data-open-theme="${esc(fullT.theme_id)}">
              <strong>✨ ${esc(fullT.title_he)}</strong>
              <div style="color:var(--ink-muted);font-size:0.76rem;margin-top:0.15rem;">${esc(distinctive_contribution_he)}</div>
            </a>
          `
            )
            .join("")}
        </div>
      </div>
    `
    : "";

  const folioRight = dict.folioSecYear(
    tocEntry.section_title_he || "",
    m.year.hebrew,
    sectionTitleUi(m.section_id, tocEntry.section_title_he || ""),
    m.year.numeric
  );
  const occChipText = formatOccasionUi(m.occasion.label_he, m.year.numeric);
  const eraChipText = eraLabelUi(m.year.historical_era, m.year.era_label_he);

  const chSibBadge =
    m.provenance?.chapter_maamar_count > 1 && m.provenance?.maamar_index_in_chapter
      ? `<span class="occ-chip sibling" ${dirAttr}>${esc(dict.chapterSiblingBadge(m.provenance.maamar_index_in_chapter, m.provenance.chapter_maamar_count))}</span>`
      : "";

  const lastTrail = state.returnTrail.length ? state.returnTrail[state.returnTrail.length - 1] : null;
  const returnTrailHtml = lastTrail
    ? `
      <div class="return-trail-bar no-print" ${dirAttr}>
        <span>${esc(dict.returnToLabel)} <a href="${esc(buildMaamarUrl(lastTrail.maamarId, { seg: lastTrail.seg, sub: lastTrail.sub }))}" class="return-trail-btn" data-return-trail="1" dir="rtl">${esc(lastTrail.titleHe)}</a></span>
        <button type="button" class="seg-tool-btn" data-clear-trail="1" aria-label="${esc(dict.cancelBtn)}">✕</button>
      </div>
    `
    : "";

  const pinnedKushya = activeKushya || (m.mavo.kushyos || [])[0] || null;
  const kinyanToolbarHtml = isKinyan
    ? `
      <div class="kinyan-toolbar-strip no-print" ${dirAttr}>
        ${
          pinnedKushya
            ? `<div class="kinyan-pinned-kushya" dir="rtl"><strong>${esc(dict.kinyanPinnedPrefix)}</strong> ${esc(pinnedKushya.question_he)}</div>`
            : `<div class="kinyan-pinned-kushya" ${dirAttr}>${esc(dict.modeKinyan)}</div>`
        }
        <div class="kinyan-toolbar-btns">
          <button type="button" class="subtle-btn" data-kinyan-action="reveal-all">${esc(dict.kinyanRevealAll)}</button>
          <button type="button" class="subtle-btn" data-kinyan-action="reset">${esc(dict.kinyanResetAll)}</button>
        </div>
      </div>
    `
    : "";

  sheet.innerHTML = `
    ${returnTrailHtml}
    <div class="running-folio-head" ${dirAttr}>
      <span ${dirAttr}>${esc(folioRight)}</span>
      <span class="folio-center-title" ${dirAttr}>${esc(dict.folioCenterTitle)}</span>
      <span ${dirAttr}>${esc(occChipText)}</span>
    </div>

    <header class="maamar-title-banner">
      <div class="maamar-occasion-chips" ${dirAttr}>
        <span class="occ-chip" ${dirAttr}>${esc(occChipText)}</span>
        <span class="occ-chip era" ${dirAttr}>${esc(eraChipText)}</span>
        ${chSibBadge}
      </div>
      <h2 class="maamar-display-title" dir="rtl">${esc(m.title.header_he)}</h2>
      ${m.title.subtitle_he ? `<p class="maamar-display-subtitle" dir="rtl">${esc(m.title.subtitle_he)}</p>` : ""}
    </header>

    ${mavoHtml}
    ${kinyanToolbarHtml}

    <div class="segments-stream">
      ${segmentsHtml}
    </div>

    ${hearotHtml}
    ${iyunimHtml}
    ${themesStripHtml}

    <footer class="maamar-footer-nav no-print" ${dirAttr}>
      <div>
        ${
          prevM
            ? `<a class="subtle-btn" ${dirAttr} href="${esc(buildMaamarUrl(prevM.maamar_id))}" rel="prev" data-nav-mid="${esc(prevM.maamar_id)}">
                 <span ${dirAttr}>${esc(dict.prevMaamarPrefix)}</span>
                 <bdi dir="rtl">${esc(prevM.header_he.slice(0, 38))}</bdi>
               </a>`
            : ""
        }
      </div>
      <div>
        ${
          nextM
            ? `<a class="subtle-btn" ${dirAttr} href="${esc(buildMaamarUrl(nextM.maamar_id))}" rel="next" data-nav-mid="${esc(nextM.maamar_id)}">
                 <span ${dirAttr}>${esc(dict.nextMaamarPrefix)}</span>
                 <bdi dir="rtl">${esc(nextM.header_he.slice(0, 38))}</bdi>${isEn() ? " →" : " ←"}
               </a>`
            : ""
        }
      </div>
    </footer>
  `;

  sheet.querySelectorAll("[data-reveal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextSet = new Set(state.kinyanRevealed);
      nextSet.add(btn.dataset.reveal);
      router.navigate(
        getCurrentStateRoute({ revealed: serializeRevealedSet(nextSet) }),
        { replace: true, info: { source: "reveal", preserveFocus: true } }
      );
    });
  });

  const setCitationHover = (cid, active) => {
    sheet.querySelectorAll(".cit-phrase").forEach((ph) => {
      const ids = (ph.dataset.citIds || "").split(" ");
      if (ids.includes(cid)) ph.classList.toggle("cit-hover", active);
    });
    sheet.querySelectorAll(".cit-sup").forEach((sup) => {
      if (sup.dataset.citId === cid) sup.classList.toggle("cit-hover", active);
    });
  };

  const applyIyunFilters = () => {
    const sf = state.iyunStreamFilter || "all";
    const cf = state.iyunCourtFilter || "all";
    sheet.querySelectorAll(".iyun-card[data-stream]").forEach((card) => {
      const showStream = sf === "all" || card.dataset.stream === sf;
      const showCourt = cf === "all" || card.dataset.court === cf;
      card.classList.toggle("hidden", !(showStream && showCourt));
    });
  };

  sheet.querySelectorAll("[data-iyun-stream]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextF = btn.dataset.iyunStream || "all";
      state.iyunStreamFilter = nextF;
      sheet.querySelectorAll("[data-iyun-stream]").forEach((b) => {
        const isAct = b.dataset.iyunStream === nextF;
        b.classList.toggle("active", isAct);
        b.setAttribute("aria-pressed", String(isAct));
      });
      applyIyunFilters();
    });
  });

  sheet.querySelectorAll("[data-iyun-court]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextC = btn.dataset.iyunCourt || "all";
      state.iyunCourtFilter = nextC;
      sheet.querySelectorAll("[data-iyun-court]").forEach((b) => {
        const isAct = b.dataset.iyunCourt === nextC;
        b.classList.toggle("active", isAct);
        b.setAttribute("aria-pressed", String(isAct));
      });
      applyIyunFilters();
    });
  });

  sheet.querySelectorAll("[data-cit-id]").forEach((el) => {
    el.addEventListener("mouseenter", () => {
      setCitationHover(el.dataset.citId, true);
    });
    el.addEventListener("mouseleave", () => {
      setCitationHover(el.dataset.citId, false);
    });
  });
}

/* ==========================================================================
   "AYEN BIFNIM" SOURCE & BLIND AUDIT DRAWER
   ========================================================================== */

function renderSourceLicenseBar(item, compact = false) {
  if (!item) return "";
  const prov = item.source_provider || "sefaria";
  if (prov === "unavailable") return "";
  const dict = t();
  const dirAttr = uiDirAttr();
  const lic = (item.source_license || "").trim();
  const licUrl = safeHttpUrl(item.source_license_url);
  const verTitle = (item.source_version_title || "").trim();
  const verUrl = safeHttpUrl(item.source_version_url);
  if (!lic && !verTitle) return "";

  const provLbl = providerLabelUi(prov);
  const verHtml = verTitle
    ? verUrl
      ? `<a class="source-license-link" dir="auto" href="${esc(verUrl)}" target="_blank" rel="noopener">${esc(verTitle)}</a>`
      : `<span dir="auto">${esc(verTitle)}</span>`
    : "";
  const licBadge = lic
    ? licUrl
      ? `<a class="source-license-chip" dir="ltr" href="${esc(licUrl)}" target="_blank" rel="noopener">${esc(lic)}</a>`
      : `<span class="source-license-chip" dir="ltr">${esc(lic)}</span>`
    : "";

  if (compact) {
    return `
      <div class="parallel-license-line" ${dirAttr}>
        <span class="source-license-prefix">${esc(dict.sourceLicensePrefix)}</span>
        <span class="heara-provider-tag" ${dirAttr}>${esc(provLbl)}</span>
        ${verHtml ? `<span class="source-license-sep">·</span><span class="source-license-edition">${verHtml}</span>` : ""}
        ${licBadge ? `<span class="source-license-sep">·</span>${licBadge}` : ""}
      </div>
    `;
  }

  return `
    <div class="source-license-bar" ${dirAttr}>
      <div class="source-license-row">
        <span class="source-license-prefix">${esc(dict.sourceLicensePrefix)}</span>
        <span class="heara-provider-tag" ${dirAttr}>${esc(provLbl)}</span>
        ${licBadge}
      </div>
      ${
        verHtml
          ? `<div class="source-license-row"><span class="source-license-prefix">${esc(dict.editionPrefix)}</span> <span class="source-license-edition">${verHtml}</span></div>`
          : ""
      }
    </div>
  `;
}

function buildUnavailableContextHtml(contextHe, anchorHe) {
  const ctx = String(contextHe || "").trim();
  const anc = String(anchorHe || "").trim();
  if (!ctx) return "";
  if (anc) {
    const idx = ctx.indexOf(anc);
    if (idx >= 0) {
      return (
        esc(ctx.slice(0, idx)) +
        `<mark class="unavailable-anchor-hl">${esc(ctx.slice(idx, idx + anc.length))}</mark>` +
        esc(ctx.slice(idx + anc.length))
      );
    }
  }
  return esc(ctx);
}

function fallbackSearchLinksForCit(cit) {
  const q = String(cit?.display_ref_he || "").trim();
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
      url: `https://www.google.com/search?q=${encodeURIComponent('"' + q + '"')}`,
    },
  ];
}

function renderUnavailableCitationDrawer(cit, unres) {
  hideRtPopover();
  state.activeDrawerCit = cit;
  state.activeDrawerAnchorIdx = null;
  state.activeDrawerFootnoteNum = cit._num || null;
  state.activeDrawerAuditId = null;
  state.activeDrawerParallelId = null;
  state.activeDrawerParallel = null;
  state.activeDrawerSelfRefId = null;
  state.activeDrawerSelfRef = null;

  const dict = t();
  const dirAttr = uiDirAttr();
  const drawer = document.getElementById("source-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);

  drawer.classList.add("is-unavailable");
  const titleEl = document.getElementById("drawer-title");
  titleEl.setAttribute("dir", uiDir());
  titleEl.textContent = dict.drawerUnavailTitle(refUi);

  const detailText = isEn()
    ? unres?.unavailability_detail_en || dict.unavailFallbackDetail
    : unres?.unavailability_detail_he || dict.unavailFallbackDetail;

  const anchorText = (cit.source_anchor?.exact_text || "").trim();
  const contextHe = (unres?.surrounding_context_he || anchorText || "").trim();
  const contextHtml = buildUnavailableContextHtml(contextHe, anchorText);

  const workLabel = unres?.work_title_he || cit.display_ref_he || "";
  const locusLabel = unres?.locator_he || "";
  const authorLabel = unres?.author_or_tradition_he || "";
  const catLabel = enumLabelUi(CATEGORY_LABELS, unres?.category || cit.category);
  const modeLabel = enumLabelUi(CITATION_MODE_LABELS, unres?.citation_mode || cit.citation_mode);
  const roleLabel = enumLabelUi(USAGE_ROLE_LABELS, unres?.usage_role || cit.usage_role);
  const reqRefs = (
    unres?.requested_refs?.length
      ? unres.requested_refs
      : cit.sefaria_ref
        ? [cit.sefaria_ref]
        : []
  ).filter(Boolean);
  const catalogId = unres?.unresolved_id || cit.unresolved_source_id || `unres-${cit.citation_id}`;

  const metaRows = [
    [dict.unavailMetaWork, workLabel, "rtl"],
    [dict.unavailMetaLocus, locusLabel, "rtl"],
    [dict.unavailMetaAuthor, authorLabel, "rtl"],
    [dict.unavailMetaCategory, catLabel, uiDir()],
    [dict.unavailMetaMode, modeLabel, uiDir()],
    [dict.unavailMetaRole, roleLabel, uiDir()],
    [dict.unavailMetaRequestedRefs, reqRefs.join(" · "), "ltr", true],
    [dict.unavailMetaCatalogId, catalogId, "ltr", true],
  ].filter(([, val]) => Boolean(val && String(val).trim()));

  const notesList = [
    unres?.attribution_note_he,
    unres?.girsa_variant_note_he || cit.diyuk_check?.girsa_variant_note_he,
    unres?.diyuk_phrase_he ? `${dict.girsaBannerPrefix} ${unres.diyuk_phrase_he}` : "",
  ].filter((x) => Boolean(x && String(x).trim()));

  const checkedProviders = unres?.checked_providers || [];
  const leads = unres?.candidate_leads || [];
  const searchLinks = unres?.search_links?.length ? unres.search_links : fallbackSearchLinksForCit(cit);

  const otherEntriesMap = new Map();
  if (unres?.source_key && state.unresolvedBySourceKey[unres.source_key]) {
    for (const o of state.unresolvedBySourceKey[unres.source_key]) {
      if (o.maamar_id && o.maamar_id !== state.currentMaamarId && !otherEntriesMap.has(o.maamar_id)) {
        otherEntriesMap.set(o.maamar_id, o);
      }
    }
  }
  const otherEntries = Array.from(otherEntriesMap.values());
  const audit = cit.verification?.audit_id ? state.auditsById[cit.verification.audit_id] : null;

  document.getElementById("drawer-body").innerHTML = `
    <div class="unavailable-source-banner" ${dirAttr}>
      <div class="unavailable-source-banner-title">
        <span aria-hidden="true">○</span>
        <span>${esc(dict.unavailBannerHeading)}</span>
      </div>
      <p class="unavailable-source-banner-desc">${esc(detailText)}</p>
    </div>

    ${
      contextHtml
        ? `
      <div class="drawer-box">
        <h4 ${dirAttr}>${esc(dict.unavailContextLabel(cit.seg_index))}</h4>
        <div class="unavailable-context-box" dir="rtl">${contextHtml}</div>
      </div>
    `
        : ""
    }

    <div class="drawer-box">
      <h4 ${dirAttr}>${esc(dict.unavailMetaHeading)}</h4>
      <div class="unavailable-meta-grid">
        ${metaRows
          .map(
            ([label, val, valDir, isCode]) => `
          <div class="unavailable-meta-row" ${dirAttr}>
            <span class="unavailable-meta-k">${esc(label)}</span>
            <span class="unavailable-meta-v" dir="${esc(valDir)}">${
              isCode ? `<code class="unavailable-code">${esc(val)}</code>` : esc(val)
            }</span>
          </div>
        `
          )
          .join("")}
      </div>
    </div>

    ${
      unres?.step_summary_he || unres?.biur_excerpt_he
        ? `
      <div class="drawer-box">
        <h4 ${dirAttr}>${esc(unres?.step_summary_he ? dict.unavailStepLabel : dict.unavailBiurLabel)}</h4>
        <div dir="rtl" style="font-family:var(--font-biur);font-size:0.98rem;line-height:1.68;color:var(--ink-secondary);">
          ${esc(unres.step_summary_he || unres.biur_excerpt_he)}
        </div>
      </div>
    `
        : ""
    }

    ${
      notesList.length
        ? `
      <div class="drawer-box">
        <h4 ${dirAttr}>${esc(dict.unavailNotesLabel)}</h4>
        ${notesList
          .map((n) => `<div dir="rtl" style="margin-top:0.3rem;color:var(--ink-secondary);">${esc(n)}</div>`)
          .join("")}
      </div>
    `
        : ""
    }

    ${
      cit.cited_via?.length || cit.chain_children?.length
        ? `<div class="drawer-box">${renderChainChipsHtml(cit, dict, dirAttr, true)}</div>`
        : ""
    }

    ${
      checkedProviders.length
        ? `
      <div class="drawer-box">
        <h4 ${dirAttr}>${esc(dict.unavailProvidersLabel)}</h4>
        <div class="unavailable-providers-list">
          ${checkedProviders
            .map(
              (cp) => `
            <div class="provider-pill" ${dirAttr}>
              <strong>${esc(providerLabelUi(cp.provider))}</strong>
              <span class="provider-pill-status">· ${esc(enumLabelUi(PROVIDER_CHECK_STATUS_LABELS, cp.status))}</span>
              ${cp.query ? `<span class="provider-pill-query">· <bdi dir="auto">${esc(cp.query)}</bdi></span>` : ""}
              ${cp.detail ? `<span class="provider-pill-detail"> (${esc(cp.detail)})</span>` : ""}
            </div>
          `
            )
            .join("")}
        </div>
      </div>
    `
        : ""
    }

    ${
      leads.length
        ? `
      <details class="unavailable-leads-details">
        <summary ${dirAttr}>${esc(dict.unavailLeadsToggle(leads.length))}</summary>
        <p class="unavailable-leads-disclaimer" ${dirAttr}>${esc(dict.unavailLeadsDisclaimer)}</p>
        <div class="unavailable-leads-list">
          ${leads
            .map((ld) => {
              const lUrl = safeHttpUrl(ld.url);
              const pct = Math.round((ld.overlap || 0) * 100);
              return `
                <div class="unavailable-lead-item">
                  <div ${dirAttr} style="display:flex;justify-content:space-between;align-items:baseline;gap:0.5rem;flex-wrap:wrap;">
                    <span class="provider-pill">${esc(providerLabelUi(ld.provider))} · ${pct}%</span>
                    ${
                      lUrl
                        ? `<a class="ext-link" dir="ltr" href="${esc(lUrl)}" target="_blank" rel="noopener">${esc(ld.ref)} ↗</a>`
                        : `<span dir="ltr">${esc(ld.ref)}</span>`
                    }
                  </div>
                  ${
                    ld.excerpt_preview_he
                      ? `<div dir="rtl" style="font-family:var(--font-makor);margin-top:0.35rem;font-size:0.86rem;color:var(--ink-muted);">${esc(ld.excerpt_preview_he)}</div>`
                      : ""
                  }
                </div>
              `;
            })
            .join("")}
        </div>
      </details>
    `
        : ""
    }

    ${
      searchLinks.length
        ? `
      <div class="drawer-box">
        <h4 ${dirAttr}>${esc(dict.unavailSearchLabel)}</h4>
        <div class="unavailable-search-links">
          ${searchLinks
            .map((sl) => {
              const sUrl = safeHttpUrl(sl.url);
              if (!sUrl) return "";
              const lbl = isEn() ? sl.label_en || sl.label_he : sl.label_he || sl.label_en;
              return `<a class="unavailable-search-link ext-link" ${dirAttr} href="${esc(sUrl)}" target="_blank" rel="noopener">${esc(lbl)} ↗</a>`;
            })
            .join("")}
        </div>
      </div>
    `
        : ""
    }

    ${
      otherEntries.length
        ? `
      <div class="drawer-box">
        <h4 ${dirAttr}>${esc(dict.unavailOtherAppearances(otherEntries.length))}</h4>
        <div style="display:flex;flex-direction:column;gap:0.4rem;margin-top:0.4rem;">
          ${otherEntries
            .map(
              (o) => `
            <a class="heara-item" href="${esc(buildMaamarUrl(o.maamar_id, { seg: o.seg_index }))}">
              <div dir="rtl" style="font-weight:600;">${esc(o.maamar_header_he)}</div>
              <div dir="rtl" style="font-size:0.82rem;color:var(--ink-muted);">${esc(o.section_title_he)} · ${esc(o.year_he)}</div>
            </a>
          `
            )
            .join("")}
        </div>
      </div>
    `
        : ""
    }

    ${
      audit
        ? `
      <div class="drawer-box" style="margin-top:0.75rem;border-color:var(--unavail-border);">
        <h4 ${dirAttr}>${esc(dict.auditReceiptHeader(audit.audit_id))}</h4>
        <div ${dirAttr}>${esc(dict.auditDetChecksUnavailable)}</div>
      </div>
    `
        : ""
    }

    <div class="drawer-report-row no-print" ${dirAttr}>
      <button type="button" class="subtle-btn" data-report-drawer="citation">${esc(dict.reportMistakeItemBtn)}</button>
    </div>
  `;

  openDrawerDom(true);
}

function renderCitationDrawer(cit, anchorIdx = 0) {
  if (isSourceTextUnavailable(cit)) {
    const unres =
      (cit?.unresolved_source_id && state.unresolvedById[cit.unresolved_source_id]) ||
      (cit?.citation_id && state.unresolvedByCitId[cit.citation_id]) ||
      null;
    renderUnavailableCitationDrawer(cit, unres);
    return;
  }

  hideRtPopover();
  const normAnchorIdx = Number(anchorIdx) > 0 && cit.extra_anchors?.[Number(anchorIdx) - 1] ? Number(anchorIdx) : 0;
  state.activeDrawerCit = cit;
  state.activeDrawerAnchorIdx = normAnchorIdx || null;
  state.activeDrawerFootnoteNum = cit._num || null;
  state.activeDrawerAuditId = null;
  state.activeDrawerParallelId = null;
  state.activeDrawerParallel = null;
  state.activeDrawerSelfRefId = null;
  state.activeDrawerSelfRef = null;

  const dict = t();
  const dirAttr = uiDirAttr();
  const drawer = document.getElementById("source-drawer");
  drawer.classList.remove("is-unavailable");
  const backdrop = document.getElementById("drawer-backdrop");
  const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);

  const titleEl = document.getElementById("drawer-title");
  titleEl.setAttribute("dir", uiDir());
  titleEl.textContent = dict.drawerCitTitle(refUi);

  const activeAnchor = normAnchorIdx > 0 ? cit.extra_anchors[normAnchorIdx - 1] : cit.source_anchor;
  const activeExtra = normAnchorIdx > 0 ? cit.extra_anchors?.[normAnchorIdx - 1] : null;
  const activeRawExcerpt =
    (normAnchorIdx > 0 && activeExtra?.excerpt_he) ||
    cit.canonical_excerpt_he ||
    "";
  const activeQuoteSpans = normAnchorIdx > 0 ? activeExtra?.quote_spans : cit.quote_spans;
  const activeDiyukSpan = !(normAnchorIdx > 0 && activeExtra?.excerpt_he)
    ? cit.diyuk_check?.diyuk_span
    : null;
  const snippetHtml = highlightCitationExcerpt(
    activeRawExcerpt,
    { quoteSpans: activeQuoteSpans, diyukSpan: activeDiyukSpan },
    esc
  );

  let otherAppearances = [];
  for (const corp of state.sources?.corpora || []) {
    for (const bk of corp.books || []) {
      for (const loc of bk.loci || []) {
        if (loc.sefaria_ref === cit.sefaria_ref) {
          otherAppearances = loc.appearances.filter((a) => a.maamar_id !== state.currentMaamarId);
        }
      }
    }
  }

  const audit = state.auditsById[cit.verification.audit_id];
  const methodBadge =
    cit.verification.method === "deterministic_ngram" ? dict.methodDeterministic : dict.methodBlindAgent;

  const motifEntry = cit.motif_id ? state.collectiveMotifsById[cit.motif_id] : null;
  if (cit.motif_id && !motifEntry) {
    state.collectiveMotifsReady.then(() => {
      if (state.activeDrawerCit === cit && state.collectiveMotifsById[cit.motif_id]) {
        renderCitationDrawer(cit, anchorIdx);
      }
    });
  }
  const inlineWitnesses = Array.isArray(cit.collective_witnesses) ? cit.collective_witnesses : [];
  const indexWitnessByRef = new Map((motifEntry?.witnesses || []).map((w) => [w.sefaria_ref, w]));
  const mergedAdditionalWitnesses = inlineWitnesses.map((cw) => {
    const idxW = indexWitnessByRef.get(cw.sefaria_ref);
    return {
      ...idxW,
      ...cw,
      canonical_excerpt_he: idxW?.canonical_excerpt_he || cw.canonical_excerpt_he || "",
      quote_spans: idxW?.quote_spans || cw.quote_spans,
    };
  });
  const totalWitnessCount = 1 + mergedAdditionalWitnesses.length;
  const motifCrossOccs = (motifEntry?.occurrences || []).filter(
    (occ) => !(occ.maamar_id === state.currentMaamarId && occ.citation_id === cit.citation_id)
  );

  document.getElementById("drawer-body").innerHTML = `
    <div ${dirAttr} style="margin-bottom:1rem;display:flex;gap:0.4rem;align-items:center;flex-wrap:wrap;">
      <span class="occ-chip" dir="rtl">${esc(refUi)}</span>
      <span class="seg-role-tag" ${dirAttr}>${esc(methodBadge)}</span>
      ${
        cit.motif_id || mergedAdditionalWitnesses.length
          ? `<span class="occ-chip era" ${dirAttr}>${esc(dict.collectiveBadgeLabel(totalWitnessCount))}</span>`
          : ""
      }
    </div>

    <div class="iyun-quote" dir="rtl" style="font-size:1.12rem;line-height:1.85;">
      ${snippetHtml}
    </div>

    <div style="margin:0.85rem 0;font-size:0.92rem;color:var(--ink-secondary);">
      <div ${dirAttr} style="font-weight:700;margin-bottom:0.2rem;">${esc(dict.quoteInSmLabel(intToGematria(cit.seg_index), cit.seg_index))}</div>
      <div dir="rtl">”${esc(activeAnchor.exact_text)}“</div>
    </div>

    ${
      cit.attribution_note_he
        ? renderLabeledHebrewCard("yesod-card", dict.identifiedSourcePrefix, esc(cit.attribution_note_he))
        : ""
    }

    ${
      cit.diyuk_check?.has_verbal_diyuk
        ? `<div style="margin:0.55rem 0;" ${dirAttr}>
             <span class="diyuk-badge${cit.diyuk_check.diyuk_phrase_in_sefaria ? " is-verified" : ""}" dir="rtl">
               ${cit.diyuk_check.diyuk_phrase_in_sefaria ? "✓ " : "⚠ "}${esc(dict.verbalDiyukBadge(cit.diyuk_check.diyuk_phrase_he || ""))}
             </span>
           </div>`
        : ""
    }

    ${
      cit.diyuk_check?.girsa_variant_note_he
        ? renderLabeledHebrewCard("kinyan-prompt-banner", dict.girsaBannerPrefix, esc(cit.diyuk_check.girsa_variant_note_he))
        : ""
    }

    ${
      cit.cited_via?.length || cit.chain_children?.length
        ? `<div class="drawer-box">${renderChainChipsHtml(cit, dict, dirAttr, true)}</div>`
        : ""
    }

    ${(() => {
      const primaryUrl = safeHttpUrl(cit.source_url || cit.sefaria_url);
      const prov = cit.source_provider || "sefaria";
      const provBadge =
        prov !== "sefaria"
          ? `<span class="heara-provider-tag" ${dirAttr} style="margin-inline-end:0.5rem;">${esc(providerLabelUi(prov))}</span>`
          : "";
      if (!primaryUrl) {
        return provBadge ? `<div ${dirAttr} style="margin:1.1rem 0;">${provBadge}</div>` : "";
      }
      const btnLabel =
        prov === "sefaria" ? dict.openFullChapterSefaria : dict.openSourceOnProvider(providerLabelUi(prov));
      return `
        <div ${dirAttr} style="margin:1.1rem 0;display:flex;align-items:center;gap:0.55rem;flex-wrap:wrap;">
          ${provBadge}
          <a class="kinyan-reveal-btn ext-link" ${dirAttr} href="${esc(primaryUrl)}" target="_blank" rel="noopener">
            ${esc(btnLabel)}
          </a>
        </div>
      `;
    })()}

    ${renderSourceLicenseBar(cit)}

    <div class="drawer-report-row no-print" ${dirAttr}>
      <button type="button" class="subtle-btn" data-report-drawer="citation">${esc(dict.reportMistakeItemBtn)}</button>
    </div>

    ${
      mergedAdditionalWitnesses.length
        ? `
      <div style="margin-top:1.25rem;border-top:1px solid var(--border-subtle);padding-top:1rem;">
        <div ${dirAttr} style="font-weight:700;margin-bottom:0.6rem;">${esc(dict.additionalWitnessesLabel(mergedAdditionalWitnesses.length))}</div>
        <div class="collective-witness-list">
          ${mergedAdditionalWitnesses
            .map((w) => {
              const wRefUi = formatRefUi(w.sefaria_ref, w.display_ref_he);
              const relLbl = dict.motifRelations?.[w.relation_to_primary] || w.relation_to_primary;
              const wProv = w.source_provider || "sefaria";
              const wUrl = safeHttpUrl(w.source_url || w.sefaria_url);
              const wExcerptHtml = w.canonical_excerpt_he
                ? highlightCitationExcerpt(w.canonical_excerpt_he, { quoteSpans: w.quote_spans }, esc)
                : "";
              return `
                <div class="collective-witness-card">
                  <div class="collective-witness-head">
                    <span class="collective-witness-ref" dir="rtl">${esc(wRefUi)}</span>
                    <div class="collective-witness-meta" ${dirAttr}>
                      ${w.era_year ? `<span class="occ-chip era" dir="ltr">${esc(String(w.era_year))}</span>` : ""}
                      ${relLbl ? `<span class="seg-role-tag" ${dirAttr}>${esc(relLbl)}</span>` : ""}
                      ${wProv !== "sefaria" ? `<span class="heara-provider-tag" ${dirAttr}>${esc(providerLabelUi(wProv))}</span>` : ""}
                    </div>
                  </div>
                  ${w.note_he ? `<div class="collective-witness-note" dir="rtl">${esc(w.note_he)}</div>` : ""}
                  ${
                    wExcerptHtml
                      ? `<details class="collective-witness-details">
                           <summary ${dirAttr}>${esc(dict.showExcerptLabel)}</summary>
                           <div class="iyun-quote collective-witness-excerpt" dir="rtl">${wExcerptHtml}</div>
                         </details>`
                      : ""
                  }
                  ${
                    wUrl
                      ? `<div style="margin-top:0.35rem;" ${dirAttr}>
                           <a class="ext-link" href="${esc(wUrl)}" target="_blank" rel="noopener">${esc(
                             wProv === "sefaria" ? dict.openInSefaria : dict.openSourceOnProvider(providerLabelUi(wProv))
                           )}</a>
                         </div>`
                      : ""
                  }
                </div>
              `;
            })
            .join("")}
        </div>
      </div>`
        : ""
    }

    ${
      motifCrossOccs.length
        ? `
      <div style="margin-top:1.25rem;border-top:1px solid var(--border-subtle);padding-top:1rem;">
        <div ${dirAttr} style="font-weight:700;margin-bottom:0.55rem;">${esc(dict.motifCrossYearsLabel(motifCrossOccs.length))}</div>
        <div class="locus-chips">
          ${motifCrossOccs
            .map((occ) => {
              const te = state.tocById[occ.maamar_id];
              const secLbl = te ? sectionTitleUi(te.section_id, occ.section_title_he) : occ.section_title_he;
              const yrLbl = yearDisplayUi(occ.year_he, occ.year_numeric || te?.year_numeric);
              return `
                <a class="locus-chip" href="${esc(buildMaamarUrl(occ.maamar_id, { seg: occ.seg_index, footnote: occ.citation_id }))}">
                  <div class="chip-meta-en" ${dirAttr}>${esc(secLbl)} · ${esc(yrLbl)}</div>
                  <div dir="rtl"><strong>${esc(occ.maamar_header_he)}</strong> — ${esc(occ.cue_he)}</div>
                </a>
              `;
            })
            .join("")}
        </div>
      </div>`
        : ""
    }

    ${
      otherAppearances.length
        ? `
      <div style="margin-top:1.4rem;border-top:1px solid var(--border-subtle);padding-top:1rem;">
        <div ${dirAttr} style="font-weight:700;margin-bottom:0.55rem;">${esc(dict.otherAppearancesLabel(otherAppearances.length))}</div>
        <div class="locus-chips">
          ${otherAppearances
            .map((a) => {
              const te = state.tocById[a.maamar_id];
              const secLbl = te ? sectionTitleUi(te.section_id, a.section_title_he) : a.section_title_he;
              const yrLbl = yearDisplayUi(a.year_he, te?.year_numeric);
              return `
                <a class="locus-chip" href="${esc(buildMaamarUrl(a.maamar_id, { seg: a.seg_index }))}">
                  <div class="chip-meta-en" ${dirAttr}>${esc(secLbl)} · ${esc(yrLbl)}</div>
                  <div dir="rtl">${esc(a.maamar_header_he)}</div>
                </a>
              `;
            })
            .join("")}
        </div>
      </div>`
        : ""
    }

    ${
      audit
        ? `
      <div style="margin-top:1.4rem;border-top:1px solid var(--border-subtle);padding-top:1rem;font-size:0.84rem;color:var(--ink-muted);">
        <div ${dirAttr} style="font-weight:700;">${esc(dict.auditReceiptHeader(audit.audit_id))}</div>
        <div ${dirAttr}>${esc(
          cit.source_provider && cit.source_provider !== "sefaria"
            ? dict.auditDetChecksExternal(
                providerLabelUi(cit.source_provider),
                Math.round((audit.deterministic_checks.ngram_jaccard_overlap || 0) * 100)
              )
            : dict.auditDetChecks(Math.round((audit.deterministic_checks.ngram_jaccard_overlap || 0) * 100))
        )}</div>
        ${
          audit.blind_agent_evaluation
            ? `<div style="margin-top:0.35rem;">
                 <div ${dirAttr} style="font-weight:600;">${esc(dict.auditIndepSummary)}</div>
                 <div dir="rtl">${esc(audit.blind_agent_evaluation.independent_target_claim_he)}</div>
               </div>`
            : ""
        }
      </div>`
        : ""
    }
  `;

  openDrawerDom(true);
}

function renderParallelDrawer(par) {
  if (!par) return;
  document.getElementById("source-drawer")?.classList.remove("is-unavailable");
  hideRtPopover();
  state.activeDrawerParallelId = par.parallel_id;
  state.activeDrawerParallel = par;
  state.activeDrawerCit = null;
  state.activeDrawerAnchorIdx = null;
  state.activeDrawerFootnoteNum = null;
  state.activeDrawerAuditId = null;
  state.activeDrawerSelfRefId = null;
  state.activeDrawerSelfRef = null;

  const dict = t();
  const dirAttr = uiDirAttr();
  const relMap = REL_LABELS[state.uiLang] || REL_LABELS.he;
  const drawer = document.getElementById("source-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  const seferUi = seferTitleUi(par.target_work?.sefer_he || "");
  const authorUi = authorNameUi(par.target_work?.author_he || "");
  const streamKey = par.target_work?.intellectual_stream || "kabbalah_rishonim";
  const streamLbl = streamLabelUi(par.target_work);
  const pRefUi = formatRefUi(par.sefaria_ref, par.display_ref_he);
  const titleEl = document.getElementById("drawer-title");
  titleEl.setAttribute("dir", uiDir());
  titleEl.textContent = dict.drawerParTitle(seferUi);

  const extHref = safeHttpUrl(par.sefaria_url) || safeHttpUrl(par.source_url);
  const openLbl = par.source_provider && par.source_provider !== "sefaria"
    ? dict.openExternalSource
    : dict.openSeferInSefaria(seferUi);
  const targetMid = par.target_maamar_id && state.tocById[par.target_maamar_id] ? par.target_maamar_id : null;
  const internalHref = targetMid ? buildMaamarUrl(targetMid) : "";
  const auditId = par.verification?.audit_id || "";
  const auditHref = auditId
    ? router.buildUrl(
        getReaderBaseRoute({
          maamarId: state.currentMaamarId,
          seg: state.currentSegIndex,
          sub: state.currentSubSegIndex,
          audit: auditId,
          footnote: null,
          parallel: null,
          kushya: state.highlightedKushyaId,
          revealed: serializeRevealedSet(state.kinyanRevealed),
        })
      )
    : "";

  const leadPrompt = par.guiding_question_he || par.one_line_note_he || "";
  const leadLbl = par.guiding_question_he ? dict.guidingQuestionPrefix : dict.oneLineNotePrefix;

  document.getElementById("drawer-body").innerHTML = `
    <div style="display:flex;gap:0.45rem;flex-wrap:wrap;align-items:center;margin-bottom:0.85rem;" ${dirAttr}>
      <span class="stream-pill stream-${esc(streamKey)}" ${dirAttr}>${esc(streamLbl)}</span>
      ${par.target_work?.court_id ? `<span class="court-pill" ${dirAttr}>${esc(courtLabelUi(par.target_work.court_id))}</span>` : ""}
      ${par.target_work?.reliability === "oral_tradition" ? `<span class="oral-tradition-badge" ${dirAttr}>${esc(dict.oralTraditionBadge)}</span>` : ""}
      <span class="seg-role-tag" ${dirAttr}>${esc(relMap[par.relationship_type] || par.relationship_type)}</span>
      ${
        par.explicit_author_self_ref
          ? `<span class="self-ref-badge" ${dirAttr}>${esc(dict.explicitSelfRefBadge)}${par.self_ref_cue_he ? ` · “${esc(par.self_ref_cue_he)}”` : ""}</span>`
          : ""
      }
    </div>
    ${
      Array.isArray(par.shared_anchors) && par.shared_anchors.length
        ? `<div class="citation-chain-bar" ${dirAttr} style="margin-bottom:0.75rem;">
             <span class="chain-role-lbl">${esc(dict.sharedAnchorsPrefix)}</span>
             ${par.shared_anchors.map((sa) => `<span class="chain-chip" dir="ltr">${esc(sa)}</span>`).join("")}
           </div>`
        : ""
    }

    <div class="drawer-box">
      <div dir="rtl" style="font-family:var(--font-makor);font-size:1.15rem;font-weight:700;color:var(--ink-primary);">
        ${esc(pRefUi)}
      </div>
      ${authorUi ? `<div ${dirAttr} style="color:var(--ink-muted);font-size:0.85rem;margin-top:0.2rem;">${esc(authorUi)}</div>` : ""}
    </div>

    ${
      leadPrompt
        ? renderLabeledHebrewCard("yesod-card", leadLbl, esc(leadPrompt))
        : ""
    }

    <blockquote class="iyun-quote" dir="rtl" style="margin:0.9rem 0;">”${esc(par.target_excerpt_he)}“</blockquote>
    ${renderSourceLicenseBar(par, false)}

    <div class="drawer-box" style="margin-top:0.9rem;">
      <p class="iyun-body" dir="rtl">
        <strong class="biur-dh-bold">${esc(par.dibur_hamatchil_he)} — </strong>${esc(par.footnote_he)}
      </p>
    </div>

    <div class="iyun-actions no-print" ${dirAttr} style="margin-top:1rem;">
      ${internalHref ? `<a class="kinyan-reveal-btn" style="padding:0.25rem 0.7rem;font-size:0.78rem;text-decoration:none;" ${dirAttr} href="${esc(internalHref)}" data-nav-mid="${esc(targetMid)}">${esc(dict.openInternalMaamar)}</a>` : ""}
      ${extHref ? `<a class="ext-link" ${dirAttr} href="${esc(extHref)}" target="_blank" rel="noopener">${esc(openLbl)}</a>` : ""}
      ${
        auditHref && par.verification?.blind_scores?.total !== undefined
          ? `<a class="subtle-btn" ${dirAttr} style="font-size:0.74rem;padding:0.2rem 0.55rem;" href="${esc(auditHref)}" data-par-audit="${esc(auditId)}">${esc(dict.blindReportBtn(par.verification.blind_scores.total))}</a>`
          : ""
      }
      <button type="button" class="subtle-btn" ${dirAttr} style="font-size:0.74rem;padding:0.2rem 0.55rem;" data-report-drawer="parallel">${esc(dict.reportMistakeItemBtn)}</button>
    </div>
  `;

  openDrawerDom(false);
}

function renderAuditDrawer(auditId) {
  document.getElementById("source-drawer")?.classList.remove("is-unavailable");
  hideRtPopover();
  state.activeDrawerAuditId = auditId;
  state.activeDrawerCit = null;
  state.activeDrawerAnchorIdx = null;
  state.activeDrawerFootnoteNum = null;
  state.activeDrawerParallelId = null;
  state.activeDrawerParallel = null;
  state.activeDrawerSelfRefId = null;
  state.activeDrawerSelfRef = null;

  const dict = t();
  const dirAttr = uiDirAttr();
  const audit = state.auditsById[auditId];
  const drawer = document.getElementById("source-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  const titleEl = document.getElementById("drawer-title");
  titleEl.setAttribute("dir", uiDir());
  titleEl.textContent = dict.drawerAuditTitle;

  if (!audit) {
    document.getElementById("drawer-body").innerHTML = `<p ${dirAttr}>${esc(dict.auditVerifiedFallback(auditId))}</p>`;
  } else {
    const ev = audit.blind_agent_evaluation || {};
    const sc = ev.scores || {};
    document.getElementById("drawer-body").innerHTML = `
      <div class="yesod-card" ${dirAttr} style="margin-bottom:1rem;">
        <strong>${esc(dict.auditIdLabel)}</strong> ${esc(audit.audit_id)}<br/>
        <strong>${esc(dict.auditIsolationTitle)}</strong> ${esc(dict.auditIsolationBody)}
      </div>
      ${
        ev.independent_source_claim_he
          ? `<div style="margin-bottom:0.85rem;">
               <div ${dirAttr} style="font-weight:700;">${esc(dict.auditBlindSourceClaim)}</div>
               <div dir="rtl">${esc(ev.independent_source_claim_he)}</div>
             </div>`
          : ""
      }
      ${
        ev.independent_target_claim_he
          ? `<div style="margin-bottom:0.85rem;">
               <div ${dirAttr} style="font-weight:700;">${esc(dict.auditBlindTargetClaim)}</div>
               <div dir="rtl">${esc(ev.independent_target_claim_he)}</div>
             </div>`
          : ""
      }
      ${
        sc.total !== undefined
          ? `<div class="avodah-card" ${dirAttr}>
               <strong>${esc(dict.auditScoreTitle(sc.total))}</strong><br/>
               ${esc(dict.auditScoreBreakdown(sc.shared_anchor, sc.conceptual_depth, sc.pedagogical_value))}
             </div>`
          : ""
      }
      ${ev.notes ? `<p dir="rtl" style="color:var(--ink-muted);font-size:0.9rem;">${esc(ev.notes)}</p>` : ""}
    `;
  }
  openDrawerDom(false);
}

function renderSelfRefDrawer(sr) {
  if (!sr) return;
  document.getElementById("source-drawer")?.classList.remove("is-unavailable");
  hideRtPopover();
  state.activeDrawerSelfRefId = sr.self_ref_id;
  state.activeDrawerSelfRef = sr;
  state.activeDrawerCit = null;
  state.activeDrawerAnchorIdx = null;
  state.activeDrawerFootnoteNum = null;
  state.activeDrawerAuditId = null;
  state.activeDrawerParallelId = null;
  state.activeDrawerParallel = null;

  const dict = t();
  const dirAttr = uiDirAttr();
  const titleEl = document.getElementById("drawer-title");
  titleEl.setAttribute("dir", uiDir());
  titleEl.textContent = dict.selfRefDrawerTitle(sr.display_ref_he || sr.target_unit_ref);

  const targetMid = sr.target_maamar_id && state.tocById[sr.target_maamar_id] ? sr.target_maamar_id : null;
  const targetToc = targetMid ? state.tocById[targetMid] : null;
  const targetSegIdx = Number(sr.target_seg_index) || 1;
  const targetSegG = intToGematria(targetSegIdx);
  const internalHref = targetMid ? buildMaamarUrl(targetMid, { seg: targetSegIdx }) : "";
  const cachedTarget = targetMid ? state.maamarCache[targetMid] : null;
  const assembledSummary = cachedTarget?.mavo?.summary_he || targetToc?.one_line_summary_he || "";
  const targetSegStep = cachedTarget
    ? (cachedTarget.segments || []).find((s) => Number(s.seg_index) === targetSegIdx)?.step_he || ""
    : "";
  const extUrl = safeHttpUrl(sr.sefaria_url);
  const segG = intToGematria(sr.seg_index);
  const shared = Array.isArray(sr.shared_source_refs) ? sr.shared_source_refs : [];

  document.getElementById("drawer-body").innerHTML = `
    <div ${dirAttr} style="margin-bottom:0.9rem;display:flex;gap:0.4rem;align-items:center;flex-wrap:wrap;">
      <span class="occ-chip" dir="rtl">${esc(sr.display_ref_he)}</span>
      <span class="seg-role-tag" ${dirAttr}>${esc(dict.methodBlindAgent)}</span>
    </div>

    ${
      targetToc
        ? `<div class="drawer-box yesod-card" data-selfref-assembled-box="1" style="margin-bottom:0.9rem;">
             <div dir="rtl" style="font-family:var(--font-makor);font-weight:700;font-size:1.08rem;color:var(--ink-primary);margin-bottom:0.2rem;">
               ${esc(targetToc.header_he)}
             </div>
             <div dir="rtl" style="font-size:0.84rem;color:var(--ink-muted);margin-bottom:0.45rem;">
               ${esc([targetToc.section_title_he, targetToc.year_he, targetToc.occasion_label_he].filter(Boolean).join(" · "))}
             </div>
             ${
               assembledSummary
                 ? `<div ${dirAttr} style="font-weight:700;font-size:0.86rem;margin-bottom:0.2rem;">${esc(dict.selfRefSummaryLabel)}</div>
                    <div data-selfref-summary-body dir="rtl" style="font-size:0.94rem;line-height:1.68;">${esc(assembledSummary)}</div>`
                 : `<div data-selfref-summary-body dir="rtl" style="font-size:0.94rem;line-height:1.68;"></div>`
             }
             <div data-selfref-seg-step style="margin-top:0.55rem;padding-top:0.45rem;border-top:1px solid var(--border-subtle, rgba(0,0,0,0.08));${targetSegStep ? "" : "display:none;"}">
               <div ${dirAttr} style="font-weight:700;font-size:0.84rem;margin-bottom:0.15rem;">${esc(dict.selfRefTargetParagraphStepLabel(targetSegG, targetSegIdx))}</div>
               <div data-selfref-seg-step-body dir="rtl" style="font-size:0.91rem;color:var(--ink-secondary);">${esc(targetSegStep)}</div>
             </div>
           </div>`
        : ""
    }

    <div ${dirAttr} style="font-weight:700;margin-bottom:0.35rem;font-size:0.92rem;">
      ${esc(sr.cue_kind === "same_maamar" ? dict.selfRefSameMaamarLabel : dict.selfRefTargetLabel)}
    </div>
    <div class="iyun-quote" dir="rtl" style="font-size:1.08rem;line-height:1.85;">
      ${esc(sr.target_excerpt_he)}
    </div>

    <div style="margin:0.85rem 0;font-size:0.92rem;color:var(--ink-secondary);">
      <div ${dirAttr} style="font-weight:700;margin-bottom:0.2rem;">${esc(dict.selfRefAnchorExcerptLabel(segG, sr.seg_index))}</div>
      <div dir="rtl">”${esc(sr.source_anchor?.exact_text || "")}“</div>
    </div>

    ${
      shared.length
        ? `<div class="citation-chain-bar" ${dirAttr} style="margin-bottom:0.9rem;">
             <span class="chain-role-lbl">${esc(dict.selfRefSharedSourcesLabel)}</span>
             ${shared.map((s) => `<span class="chain-chip" dir="ltr">${esc(s)}</span>`).join("")}
           </div>`
        : ""
    }

    <div ${dirAttr} style="margin:1.1rem 0;display:flex;gap:0.55rem;flex-wrap:wrap;">
      ${
        internalHref
          ? `<a class="kinyan-reveal-btn" ${dirAttr} href="${esc(internalHref)}">${esc(dict.selfRefOpenParagraph(targetSegG, targetSegIdx))}</a>`
          : ""
      }
      ${
        extUrl
          ? `<a class="subtle-btn ext-link" ${dirAttr} href="${esc(extUrl)}" target="_blank" rel="noopener">${esc(dict.selfRefOpenSefaria)}</a>`
          : ""
      }
      <button type="button" class="subtle-btn" ${dirAttr} data-report-drawer="selfref">${esc(dict.reportMistakeItemBtn)}</button>
    </div>
  `;

  if (targetToc && !cachedTarget && targetToc.shard_path) {
    loadData(targetToc.shard_path)
      .then((tDoc) => {
        if (!tDoc) return;
        state.maamarCache[targetMid] = tDoc;
        if (state.activeDrawerSelfRefId !== sr.self_ref_id) return;
        const bodyEl = document.querySelector("#drawer-body [data-selfref-summary-body]");
        if (bodyEl && tDoc.mavo?.summary_he) {
          bodyEl.textContent = tDoc.mavo.summary_he;
        }
        const tSeg = (tDoc.segments || []).find((s) => Number(s.seg_index) === targetSegIdx);
        const stepWrap = document.querySelector("#drawer-body [data-selfref-seg-step]");
        const stepBody = document.querySelector("#drawer-body [data-selfref-seg-step-body]");
        if (stepWrap && stepBody && tSeg?.step_he) {
          stepBody.textContent = tSeg.step_he;
          stepWrap.style.display = "";
        }
      })
      .catch(() => {});
  }

  openDrawerDom(false);
}

function openDrawerDom(isCitation = false) {
  const drawer = document.getElementById("source-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  const prevBtn = document.getElementById("btn-drawer-prev-cit");
  const nextBtn = document.getElementById("btn-drawer-next-cit");
  if (prevBtn) prevBtn.classList.toggle("hidden", !isCitation);
  if (nextBtn) nextBtn.classList.toggle("hidden", !isCitation);
  backdrop?.classList.remove("hidden");
  drawer?.classList.remove("hidden");
  syncDrawerDockLayout();
}

function closeDrawerDom() {
  state.activeDrawerCit = null;
  state.activeDrawerAnchorIdx = null;
  state.activeDrawerFootnoteNum = null;
  state.activeDrawerAuditId = null;
  state.activeDrawerParallelId = null;
  state.activeDrawerParallel = null;
  state.activeDrawerSelfRefId = null;
  state.activeDrawerSelfRef = null;
  const drawer = document.getElementById("source-drawer");
  drawer.classList.add("hidden");
  drawer.classList.remove("is-unavailable");
  document.getElementById("drawer-backdrop").classList.add("hidden");
  syncDrawerDockLayout();
}

/* ==========================================================================
   TOPICS, QUESTIONS & HALACHA-CHASSIDUS BRIDGES VIEW
   ========================================================================== */

async function ensureAllMaamarimLoadedForQuestions() {
  const missing = state.flatTocList.filter((e) => !state.maamarCache[e.maamar_id]);
  if (!missing.length) return;
  const CONCURRENCY = 12;
  let idx = 0;
  async function worker() {
    while (idx < missing.length) {
      const entry = missing[idx++];
      state.maamarCache[entry.maamar_id] = await loadData(entry.shard_path);
    }
  }
  await Promise.all(
    Array.from({ length: Math.min(CONCURRENCY, missing.length) }, () => worker())
  );
}

async function renderTopicsView(signal = null) {
  const area = document.getElementById("topics-content");
  if (!area || !state.topics) return;
  const dict = t();
  const dirAttr = uiDirAttr();
  const targetSubtab = state.topicSubtab;
  const targetQuery = state.topicQuery;
  const q = targetQuery.trim().toLowerCase();

  if (targetSubtab === "concepts") {
    const facetsById = {};
    for (const f of state.topics?.facets || []) facetsById[f.facet_id] = f;

    const cards = (state.topics?.topics || [])
      .filter(
        (top) =>
          !q ||
          matchesQuery(
            [
              top.term_he,
              ...(top.aliases_he || []),
              top.glossary_definition_he,
              FACET_LABELS_EN[top.facet_id] || "",
            ],
            q,
            { domain: "topic" }
          )
      )
      .map((top) => {
        const facet = facetsById[top.facet_id];
        const facetText = isEn()
          ? FACET_LABELS_EN[top.facet_id] || facet?.label_he
          : facet?.label_he;
        return `
          <div class="index-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:0.6rem;flex-wrap:wrap;margin-bottom:0.35rem;">
              <h3 dir="rtl">${esc(top.term_he)}</h3>
              ${facetText ? `<span class="occ-chip era" ${dirAttr}>${esc(facetText)}</span>` : ""}
            </div>
            <p class="glossary-def" dir="rtl">${esc(top.glossary_definition_he)}</p>
            <div class="locus-chips">
              ${top.occurrences
                .map((occ) => {
                  const te = state.tocById[occ.maamar_id];
                  const secLbl = te ? sectionTitleUi(te.section_id, te.section_title_he) : occ.maamar_id;
                  const yrLbl = te ? yearDisplayUi(te.year_he, te.year_numeric) : "";
                  return `
                    <a class="locus-chip" href="${esc(buildMaamarUrl(occ.maamar_id, { seg: occ.seg_indices[0] }))}">
                      <div class="chip-meta-en" ${dirAttr}>${esc(te ? `${secLbl} · ${yrLbl}` : occ.maamar_id)}</div>
                      <div dir="rtl">${esc(occ.angle_summary_he)}</div>
                    </a>
                  `;
                })
                .join("")}
            </div>
          </div>
        `;
      })
      .join("");
    area.innerHTML = cards || `<p ${dirAttr} style="text-align:center;color:var(--ink-muted);">${esc(dict.noTopicsFound)}</p>`;
  } else if (targetSubtab === "questions") {
    area.innerHTML = `<div class="loading-state" ${dirAttr}>${esc(dict.loadingQuestions)}</div>`;
    await Promise.all([ensureAllMaamarimLoadedForQuestions(), state.graphReady]);
    if (
      signal?.aborted ||
      state.topicSubtab !== targetSubtab ||
      state.topicQuery !== targetQuery
    ) {
      return;
    }

    const matrixCards = (state.graph?.kushya_matrix || [])
      .filter(
        (km) =>
          !q ||
          matchesQuery(
            [
              km.label_he,
              km.question_summary_he,
              ...(km.occurrences || []).flatMap((o) => [o.title_he, o.year_he]),
            ],
            q,
            { domain: "topic" }
          )
      )
      .slice(0, 30)
      .map(
        (km) => `
        <div class="index-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.35rem;">
            <h3 dir="rtl">${esc(km.label_he)}</h3>
            <span class="occ-chip era" dir="ltr">${km.occurrences.length}×</span>
          </div>
          <p class="glossary-def" dir="rtl">${esc(km.question_summary_he)}</p>
          <div class="locus-chips">
            ${km.occurrences
              .map((occ) => {
                const secLbl = sectionTitleUi(occ.parsha_id, occ.parsha_id);
                const yrLbl = yearDisplayUi(occ.year_he, occ.year_num);
                return `
                  <a class="locus-chip" href="${esc(buildMaamarUrl(occ.maamar_id, { seg: occ.seg_index }))}">
                    <div class="chip-meta-en" ${dirAttr}>${esc(`${secLbl} · ${yrLbl}`)}</div>
                    <div dir="rtl">${esc(occ.title_he)}</div>
                  </a>
                `;
              })
              .join("")}
          </div>
        </div>
      `
      )
      .join("");

    const items = [];
    for (const entry of state.flatTocList) {
      const m = state.maamarCache[entry.maamar_id];
      const secLbl = sectionTitleUi(entry.section_id, entry.section_title_he);
      const yrLbl = yearDisplayUi(entry.year_he, entry.year_numeric);
      for (const k of m?.mavo?.kushyos || []) {
        items.push({
          kind: dict.kindDiscourseKushya,
          question: k.question_he,
          maamar_id: entry.maamar_id,
          seg: k.raised_in_seg,
          kushyaId: k.kushya_id,
          metaUi: `${secLbl} · ${yrLbl}`,
          headerHe: entry.header_he,
        });
      }
      for (const p of m?.parallels || []) {
        items.push({
          kind: dict.kindParallelIyun(seferTitleUi(p.target_work.sefer_he)),
          question: p.guiding_question_he,
          maamar_id: entry.maamar_id,
          seg: p.seg_index,
          kushyaId: null,
          metaUi: `${secLbl} · ${yrLbl}`,
          headerHe: entry.header_he,
        });
      }
    }
    const filtered = items.filter(
      (it) => !q || matchesQuery([it.question, it.metaUi, it.headerHe, it.kind], q, { domain: "topic" })
    );
    const singleHtml = filtered
      .map(
        (it) => `
        <a class="index-card index-card-link" href="${esc(buildMaamarUrl(it.maamar_id, { seg: it.seg, kushya: it.kushyaId }))}">
          <div ${dirAttr} style="margin-bottom:0.4rem;">
            <span class="occ-chip" ${dirAttr} style="display:inline-block;">${esc(it.kind)}</span>
          </div>
          <h3 dir="rtl" style="font-size:1.15rem;">${esc(it.question || it.headerHe)}</h3>
          <div ${dirAttr} style="color:var(--brand-navy);font-size:0.84rem;margin-top:0.35rem;">
            <span ${dirAttr}>${esc(dict.fromMaamarPrefix)} ${esc(it.metaUi)} — </span>
            <bdi dir="rtl">${esc(it.headerHe)}</bdi>${isEn() ? " →" : " ←"}
          </div>
        </a>
      `
      )
      .join("");
    area.innerHTML =
      (matrixCards ? `<h3 class="graph-section-heading" ${dirAttr}>${esc(dict.kushyaMatrixHeading)}</h3>${matrixCards}` : "") +
      (singleHtml ? `<h3 class="graph-section-heading" ${dirAttr}>${esc(dict.kushyaSingleHeading)}</h3>${singleHtml}` : "") ||
      `<p ${dirAttr} style="text-align:center;color:var(--ink-muted);">${esc(dict.noTopicsFound)}</p>`;
  } else if (targetSubtab === "bridges") {
    area.innerHTML = `<div class="loading-state" ${dirAttr}>${esc(dict.loadingBridges)}</div>`;
    await Promise.all([ensureAllMaamarimLoadedForQuestions(), state.graphReady]);
    if (
      signal?.aborted ||
      state.topicSubtab !== targetSubtab ||
      state.topicQuery !== targetQuery
    ) {
      return;
    }

    const halachaClusters = (state.graph?.halacha_bridge_graph || [])
      .filter(
        (hb) =>
          !q ||
          matchesQuery(
            [
              hb.halacha_display_he,
              hb.halacha_work_he,
              ...(hb.occurrences || []).flatMap((o) => [o.title_he, o.synthesis_excerpt_he]),
            ],
            q,
            { domain: "sefer" }
          )
      )
      .slice(0, 30)
      .map(
        (hb) => `
        <div class="index-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.35rem;">
            <h3 dir="rtl">${esc(hb.halacha_display_he)}</h3>
            <span class="occ-chip era" dir="rtl">${esc(hb.halacha_work_he)} (${hb.occurrences.length})</span>
          </div>
          <div class="locus-chips">
            ${hb.occurrences
              .slice(0, 8)
              .map((occ) => {
                const secLbl = sectionTitleUi(occ.parsha_id, occ.parsha_id);
                return `
                  <a class="locus-chip" href="${esc(buildMaamarUrl(occ.maamar_id, { seg: occ.seg_index }))}">
                    <div class="chip-meta-en" ${dirAttr}>${esc(`${secLbl} · ${occ.year_he}`)}</div>
                    <div dir="rtl">${esc(occ.title_he)}</div>
                  </a>
                `;
              })
              .join("")}
          </div>
        </div>
      `
      )
      .join("");

    const rarePairsHtml = (state.graph?.rare_pair_bridges || [])
      .filter(
        (rp) =>
          !q ||
          matchesQuery(
            [
              rp.display_a_he,
              rp.display_b_he,
              ...(rp.external_bridges || []).map((eb) => eb.target_work_he),
            ],
            q,
            { domain: "sefer" }
          )
      )
      .slice(0, 20)
      .map(
        (rp) => `
        <div class="index-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.35rem;">
            <h3 dir="rtl">${esc(rp.display_a_he)} + ${esc(rp.display_b_he)}</h3>
            <span class="occ-chip" dir="ltr">IDF ${Number(rp.pair_idf_score || 0).toFixed(1)}</span>
          </div>
          <div class="locus-chips">
            ${rp.maamar_occurrences
              .map(
                (occ) => `
                <a class="locus-chip" href="${esc(buildMaamarUrl(occ.maamar_id, { seg: occ.seg_index_a }))}">
                  <div class="chip-meta-en" ${dirAttr}>${esc(`${sectionTitleUi(occ.parsha_id, occ.parsha_id)} · ${occ.year_he}`)}</div>
                  <div dir="rtl">${esc(occ.title_he)}</div>
                </a>
              `
              )
              .join("")}
          </div>
          ${
            rp.external_bridges?.length
              ? `<div class="citation-chain-bar" ${dirAttr} style="margin-top:0.5rem;">
                   ${rp.external_bridges.map((eb) => `<span class="chain-chip" dir="rtl">${esc(eb.target_work_he)}</span>`).join("")}
                 </div>`
              : ""
          }
        </div>
      `
      )
      .join("");

    const bridges = [];
    for (const entry of state.flatTocList) {
      const m = state.maamarCache[entry.maamar_id];
      const br = m?.mavo?.core_yesod?.halacha_to_chassidus_bridge;
      if (br) bridges.push({ entry, br });
    }
    const filtered = bridges.filter(
      ({ br, entry }) =>
        !q ||
        matchesQuery(
          [br.halachic_topic_he, br.conceptual_translation_he, br.source_ref_he, entry.header_he],
          q,
          { domain: "all" }
        )
    );
    const mavoBridgesHtml = filtered
      .map(({ entry, br }) => {
        const secLbl = sectionTitleUi(entry.section_id, entry.section_title_he);
        const yrLbl = yearDisplayUi(entry.year_he, entry.year_numeric);
        return `
          <a class="index-card index-card-link" href="${esc(buildMaamarUrl(entry.maamar_id, { seg: 2 }))}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.35rem;">
              <h3 dir="rtl">${esc(br.halachic_topic_he)}</h3>
              <span class="occ-chip era" dir="rtl">${esc(br.source_ref_he)}</span>
            </div>
            <p class="glossary-def" dir="rtl">${esc(br.conceptual_translation_he)}</p>
            <div ${dirAttr} style="color:var(--brand-navy);font-size:0.84rem;">
              <span ${dirAttr}>${esc(dict.bridgeMaamarPrefix)} ${esc(secLbl)} · ${esc(yrLbl)} — </span>
              <bdi dir="rtl">${esc(entry.header_he)}</bdi>${isEn() ? " →" : " ←"}
            </div>
          </a>
        `;
      })
      .join("");

    area.innerHTML =
      (halachaClusters ? `<h3 class="graph-section-heading" ${dirAttr}>${esc(dict.halachaBridgeGraphHeading)}</h3>${halachaClusters}` : "") +
      (rarePairsHtml ? `<h3 class="graph-section-heading" ${dirAttr}>${esc(dict.rarePairBridgeHeading)}</h3>${rarePairsHtml}` : "") +
      mavoBridgesHtml ||
      `<p ${dirAttr} style="text-align:center;color:var(--ink-muted);">${esc(dict.noTopicsFound)}</p>`;
  } else if (targetSubtab === "meshalim") {
    area.innerHTML = `<div class="loading-state" ${dirAttr}>${esc(dict.noGraphDataHint)}</div>`;
    await state.graphReady;
    if (signal?.aborted || state.topicSubtab !== targetSubtab || state.topicQuery !== targetQuery) return;
    const cards = (state.graph?.mashal_index || [])
      .filter(
        (ms) =>
          !q ||
          matchesQuery(
            [
              ms.title_he,
              ...(ms.keywords_he || []),
              ...(ms.occurrences || []).map((o) => o.excerpt_he),
            ],
            q,
            { domain: "topic" }
          )
      )
      .map(
        (ms) => `
        <div class="index-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.4rem;">
            <h3 dir="rtl">${esc(ms.title_he)}</h3>
            <span class="occ-chip era" dir="ltr">${ms.occurrences.length}×</span>
          </div>
          ${
            ms.keywords_he?.length
              ? `<div class="citation-chain-bar" ${dirAttr} style="margin-bottom:0.55rem;">
                   ${ms.keywords_he.map((kw) => `<span class="chain-chip" dir="rtl">${esc(kw)}</span>`).join("")}
                 </div>`
              : ""
          }
          <div class="locus-chips">
            ${ms.occurrences
              .slice(0, 12)
              .map(
                (occ) => `
                <a class="locus-chip" href="${esc(buildMaamarUrl(occ.maamar_id, { seg: occ.seg_index }))}">
                  <div class="chip-meta-en" ${dirAttr}>${esc(`${sectionTitleUi(occ.parsha_id, occ.parsha_id)} · ${occ.year_he}`)}</div>
                  <div dir="rtl"><strong>${esc(occ.title_he)}</strong> — ${esc(occ.excerpt_he)}</div>
                </a>
              `
              )
              .join("")}
          </div>
        </div>
      `
      )
      .join("");
    area.innerHTML =
      (cards ? `<h3 class="graph-section-heading" ${dirAttr}>${esc(dict.mashalIndexHeading)}</h3>${cards}` : "") ||
      `<p ${dirAttr} style="text-align:center;color:var(--ink-muted);">${esc(dict.noTopicsFound)}</p>`;
  } else if (targetSubtab === "motifs") {
    area.innerHTML = `<div class="loading-state" ${dirAttr}>${esc(dict.noGraphDataHint)}</div>`;
    await state.collectiveMotifsReady;
    if (signal?.aborted || state.topicSubtab !== targetSubtab || state.topicQuery !== targetQuery) return;
    const cards = (state.collectiveMotifs?.motifs || [])
      .filter(
        (m) =>
          !q ||
          matchesQuery(
            [
              m.title_he,
              m.base_locus_he || "",
              m.base_locus_ref || "",
              ...(m.witnesses || []).flatMap((w) => [w.display_ref_he, w.work_he, w.note_he || "", w.canonical_excerpt_he || ""]),
              ...(m.occurrences || []).flatMap((o) => [o.cue_he, o.anchor_exact_he, o.maamar_header_he]),
            ],
            q,
            { domain: "all" }
          )
      )
      .map((m) => {
        const witnessesHtml = (m.witnesses || [])
          .map((w) => {
            const wRefUi = formatRefUi(w.sefaria_ref, w.display_ref_he);
            const relLbl = dict.motifRelations?.[w.relation_to_primary] || w.relation_to_primary;
            const wProv = w.source_provider || "sefaria";
            const wUrl = safeHttpUrl(w.source_url || w.sefaria_url);
            const exHtml = w.canonical_excerpt_he
              ? highlightCitationExcerpt(w.canonical_excerpt_he, { quoteSpans: w.quote_spans }, esc)
              : "";
            return `
              <div class="collective-witness-card${w.is_primary ? " is-primary" : ""}">
                <div class="collective-witness-head">
                  <span class="collective-witness-ref" dir="rtl">${esc(wRefUi)}</span>
                  <div class="collective-witness-meta" ${dirAttr}>
                    ${w.era_year ? `<span class="occ-chip era" dir="ltr">${esc(String(w.era_year))}</span>` : ""}
                    ${relLbl ? `<span class="seg-role-tag" ${dirAttr}>${esc(relLbl)}</span>` : ""}
                    ${wProv !== "sefaria" ? `<span class="heara-provider-tag" ${dirAttr}>${esc(providerLabelUi(wProv))}</span>` : ""}
                  </div>
                </div>
                ${w.note_he ? `<div class="collective-witness-note" dir="rtl">${esc(w.note_he)}</div>` : ""}
                ${
                  exHtml
                    ? `<details class="collective-witness-details">
                         <summary ${dirAttr}>${esc(dict.showExcerptLabel)}</summary>
                         <div class="iyun-quote collective-witness-excerpt" dir="rtl">${exHtml}</div>
                       </details>`
                    : ""
                }
                ${
                  wUrl
                    ? `<div style="margin-top:0.35rem;" ${dirAttr}>
                         <a class="ext-link" href="${esc(wUrl)}" target="_blank" rel="noopener">${esc(
                           wProv === "sefaria" ? dict.openInSefaria : dict.openSourceOnProvider(providerLabelUi(wProv))
                         )}</a>
                       </div>`
                    : ""
                }
              </div>
            `;
          })
          .join("");
        const occsHtml = (m.occurrences || [])
          .map((occ) => {
            const te = state.tocById[occ.maamar_id];
            const secLbl = te ? sectionTitleUi(te.section_id, occ.section_title_he) : occ.section_title_he;
            const yrLbl = yearDisplayUi(occ.year_he, occ.year_numeric || te?.year_numeric);
            return `
              <a class="locus-chip" href="${esc(buildMaamarUrl(occ.maamar_id, { seg: occ.seg_index, footnote: occ.citation_id }))}">
                <div class="chip-meta-en" ${dirAttr}>${esc(secLbl)} · ${esc(yrLbl)}</div>
                <div dir="rtl"><strong>${esc(occ.maamar_header_he)}</strong> — ${esc(occ.cue_he)}</div>
              </a>
            `;
          })
          .join("");
        return `
          <div class="index-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.55rem;">
              <h3 dir="rtl">${esc(m.title_he)}</h3>
              <div style="display:flex;gap:0.35rem;flex-wrap:wrap;" ${dirAttr}>
                ${m.base_locus_he ? `<span class="chain-chip" dir="rtl">${esc(m.base_locus_he)}</span>` : ""}
                <span class="occ-chip" ${dirAttr}>${esc(dict.witnessCountChip((m.witnesses || []).length))}</span>
                <span class="occ-chip era" dir="ltr">${(m.occurrences || []).length}×</span>
              </div>
            </div>
            <div class="collective-witness-list" style="margin-bottom:0.75rem;">${witnessesHtml}</div>
            <div class="locus-chips">${occsHtml}</div>
          </div>
        `;
      })
      .join("");
    area.innerHTML =
      (cards ? `<h3 class="graph-section-heading" ${dirAttr}>${esc(dict.collectiveMotifsHeading)}</h3>${cards}` : "") ||
      `<p ${dirAttr} style="text-align:center;color:var(--ink-muted);">${esc(dict.noMotifsFound)}</p>`;
  } else {
    // targetSubtab === "lineage"
    area.innerHTML = `<div class="loading-state" ${dirAttr}>${esc(dict.noGraphDataHint)}</div>`;
    await state.graphReady;
    if (signal?.aborted || state.topicSubtab !== targetSubtab || state.topicQuery !== targetQuery) return;
    const arrow = isEn() ? "→" : "←";
    const cards = (state.graph?.lineage_triads || [])
      .filter(
        (tr) =>
          !q ||
          matchesQuery(
            [
              tr.title_he,
              tr.synthesis_summary_he,
              ...(tr.root_nodes || []).map((n) => n.target_sefer_he),
              ...(tr.avnei_nezer_nodes || []).map((n) => n.display_ref_he),
            ],
            q,
            { domain: "all" }
          )
      )
      .map(
        (tr) => `
        <div class="index-card">
          <div class="triad-flow" ${dirAttr} style="margin-bottom:0.55rem;">
            <div class="triad-tier-box" ${dirAttr}>
              <div style="font-size:0.72rem;color:var(--ink-muted);">${esc(dict.triadRootLabel)}</div>
              <strong dir="rtl">${esc((tr.root_nodes || []).slice(0, 2).map((n) => seferTitleUi(n.target_sefer_he)).join(" · "))}</strong>
            </div>
            <span class="triad-arrow">${arrow}</span>
            <div class="triad-tier-box${(tr.avnei_nezer_nodes || []).every((n) => n.source_text_available === false) ? " is-unavailable" : ""}" ${dirAttr}>
              <div style="font-size:0.72rem;color:var(--ink-muted);">${esc(dict.triadAvneiNezerLabel)}</div>
              <strong dir="rtl">${esc((tr.avnei_nezer_nodes || []).slice(0, 2).map((n) => `${n.source_text_available === false ? "○ " : ""}${formatRefUi(n.sefaria_ref, n.display_ref_he)}`).join(" · "))}</strong>
            </div>
            <span class="triad-arrow">${arrow}</span>
            <a class="triad-tier-box is-target" style="text-decoration:none;color:inherit;" href="${esc(buildMaamarUrl(tr.maamar_id))}" ${dirAttr}>
              <div style="font-size:0.72rem;color:var(--ink-muted);">${esc(dict.triadTargetLabel)}</div>
              <strong dir="rtl">${esc(tr.title_he)}</strong>
            </a>
          </div>
          ${tr.synthesis_summary_he ? `<p class="glossary-def" dir="rtl">${esc(tr.synthesis_summary_he)}</p>` : ""}
          ${
            tr.shared_anchors?.length
              ? `<div class="citation-chain-bar" ${dirAttr}>
                   <span class="chain-role-lbl">${esc(dict.sharedAnchorsPrefix)}</span>
                   ${tr.shared_anchors.map((sa) => `<span class="chain-chip" dir="ltr">${esc(sa)}</span>`).join("")}
                 </div>`
              : ""
          }
        </div>
      `
      )
      .join("");
    area.innerHTML =
      (cards ? `<h3 class="graph-section-heading" ${dirAttr}>${esc(dict.lineageTriadHeading)}</h3>${cards}` : "") ||
      `<p ${dirAttr} style="text-align:center;color:var(--ink-muted);">${esc(dict.noTopicsFound)}</p>`;
  }
}

/* ==========================================================================
   CANONICAL REVERSE SOURCE INDEX VIEW
   ========================================================================== */

function renderSourceCorpusPills() {
  const wrap = document.getElementById("source-corpus-pills");
  if (!wrap || !state.sources) return;
  const dict = t();
  const dirAttr = uiDirAttr();
  wrap.setAttribute("dir", uiDir());
  const corpora = state.sources?.corpora || [];
  const allActive = state.sourceCorpusFilter === "all";
  wrap.innerHTML = [
    `<a class="pill-filter ${allActive ? "active" : ""}" ${dirAttr} href="${esc(buildSourcesUrl("all", state.sourceQuery))}" data-corp="all"${allActive ? ' aria-current="page"' : ""}>${esc(dict.allSourcesPill)}</a>`,
    ...corpora.map((c) => {
      const lbl = isEn() ? CORPUS_LABELS_EN[c.corpus_id] || c.title_he : c.title_he;
      const isAct = state.sourceCorpusFilter === c.corpus_id;
      return `<a class="pill-filter ${isAct ? "active" : ""}" ${dirAttr} href="${esc(buildSourcesUrl(c.corpus_id, state.sourceQuery))}" data-corp="${esc(c.corpus_id)}"${isAct ? ' aria-current="page"' : ""}>${esc(lbl)}</a>`;
    }),
  ].join("");
}

function renderSourcesView() {
  const area = document.getElementById("sources-content");
  if (!area || !state.sources) return;
  const dict = t();
  const dirAttr = uiDirAttr();
  const q = state.sourceQuery.trim().toLowerCase();
  let html = "";

  for (const corp of state.sources?.corpora || []) {
    if (state.sourceCorpusFilter !== "all" && corp.corpus_id !== state.sourceCorpusFilter) continue;
    let booksHtml = "";
    for (const bk of corp.books || []) {
      const loci = (bk.loci || []).filter(
        (l) =>
          !q ||
          matchesQuery(
            [l.display_ref_he, l.sefaria_ref, l.canonical_snippet_he, bk.title_he],
            q,
            { domain: "sefer" }
          )
      );
      if (!loci.length) continue;

      booksHtml += loci
        .map((loc) => {
          const locTitleUi = formatRefUi(loc.sefaria_ref, loc.display_ref_he);
          const locUrl = safeHttpUrl(loc.source_url || loc.sefaria_url);
          const locProv = loc.source_provider || "sefaria";
          const locLinkLabel = locProv === "sefaria" ? dict.openInSefaria : dict.openInProvider(providerLabelUi(locProv));
          const locLic = (loc.source_license || "").trim();
          const locLicUrl = safeHttpUrl(loc.source_license_url);
          const locLicChip = locLic
            ? locLicUrl
              ? `<a class="source-license-chip" dir="ltr" href="${esc(locLicUrl)}" target="_blank" rel="noopener" title="${esc(loc.source_version_title || locLic)}">${esc(locLic)}</a>`
              : `<span class="source-license-chip" dir="ltr">${esc(locLic)}</span>`
            : "";
          return `
            <div class="index-card">
              <div ${dirAttr} style="display:flex;justify-content:space-between;align-items:baseline;gap:0.75rem;flex-wrap:wrap;">
                <h3 dir="rtl">${esc(locTitleUi)}</h3>
                <div ${dirAttr} style="display:flex;align-items:center;gap:0.45rem;flex-wrap:wrap;">
                  ${locLicChip}
                  ${
                    locUrl
                      ? `<a class="ext-link" ${dirAttr} style="font-size:0.8rem;" href="${esc(locUrl)}" target="_blank" rel="noopener">${esc(locLinkLabel)}</a>`
                      : ""
                  }
                </div>
              </div>
              <blockquote class="iyun-quote" dir="rtl" style="margin:0.45rem 0 0.75rem;">”${esc(loc.canonical_snippet_he)}“</blockquote>
              <div class="locus-chips">
                ${loc.appearances
                  .map((app) => {
                    const roleLbl = isEn()
                      ? APPEARANCE_ROLE_EN[app.role_in_maamar] || app.role_label_he
                      : app.role_label_he;
                    const te = state.tocById[app.maamar_id];
                    const secLbl = te ? sectionTitleUi(te.section_id, app.section_title_he) : app.section_title_he;
                    const yrLbl = yearDisplayUi(app.year_he, te?.year_numeric);
                    return `
                      <a class="locus-chip" href="${esc(buildMaamarUrl(app.maamar_id, { seg: app.seg_index }))}">
                        <div class="chip-meta-en" ${dirAttr}>${esc(secLbl)} · ${esc(yrLbl)} (${esc(roleLbl)})</div>
                        <div dir="rtl">${esc(app.maamar_header_he)}</div>
                      </a>
                    `;
                  })
                  .join("")}
              </div>
            </div>
          `;
        })
        .join("");
    }
    if (booksHtml) {
      const corpHeading = isEn() ? CORPUS_LABELS_EN[corp.corpus_id] || corp.title_he : corp.title_he;
      html += `
        <section style="margin-bottom:2.2rem;">
          <div class="sefer-divider-heading" ${dirAttr} style="font-size:1.3rem;">${esc(corpHeading)}</div>
          ${booksHtml}
        </section>
      `;
    }
  }

  area.innerHTML = html || `<p ${dirAttr} style="text-align:center;color:var(--ink-muted);">${esc(dict.noSourcesFound)}</p>`;
}

/* ==========================================================================
   THEMATIC CONSTELLATIONS VIEW
   ========================================================================== */

function renderThemesView() {
  const area = document.getElementById("themes-content");
  if (!area || !state.themes) return;
  const dict = t();
  const dirAttr = uiDirAttr();
  area.innerHTML = (state.themes?.themes || [])
    .map(
      (thm) => `
      <article id="theme-${esc(thm.theme_id)}" class="theme-constellation-card${thm.theme_id === state.focusedThemeId ? " is-focused-theme" : ""}">
        <div ${dirAttr} style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.5rem;">
          <span class="occ-chip" ${dirAttr}>${esc(dict.themeBadgeCount(thm.study_pathway.length))}</span>
          <span class="badge-verified" ${dirAttr}>${esc(dict.themeCoherenceBadge(Math.round(thm.verification.coherence_score * 100)))}</span>
        </div>
        <h3 dir="rtl" style="font-family:var(--font-makor);font-size:1.45rem;margin:0 0 0.5rem;"><a class="theme-title-link" href="${esc(buildThemesUrl(thm.theme_id))}">${esc(thm.title_he)}</a></h3>
        <div style="margin-bottom:0.8rem;">
          ${renderLabeledHebrewCard("kinyan-prompt-banner", dict.themeCoreQuestion, esc(thm.core_question_he))}
        </div>
        <p class="glossary-def" dir="rtl">${esc(thm.executive_synthesis_he)}</p>
        ${
          thm.chronological_evolution_note_he
            ? `<div style="margin-bottom:0.9rem;font-size:0.9rem;">
                 ${renderLabeledHebrewCard("yesod-card", dict.themeChronoEvolution, esc(thm.chronological_evolution_note_he))}
               </div>`
            : ""
        }
        <div ${dirAttr} style="font-family:var(--font-ui);font-size:0.78rem;font-weight:700;color:var(--ink-muted);">${esc(dict.themePathwayHeading)}</div>
        <div class="pathway-steps">
          ${thm.study_pathway
            .map((st) => {
              const te = state.tocById[st.maamar_id];
              const pRole = isEn()
                ? PATHWAY_ROLE_LABELS_EN[st.pathway_role] || st.pathway_role_label_he
                : st.pathway_role_label_he;
              const secLbl = te ? sectionTitleUi(te.section_id, st.section_title_he) : st.section_title_he;
              const yrLbl = yearDisplayUi(st.year_he, te?.year_numeric);
              return `
                <a class="pathway-step" href="${esc(buildMaamarUrl(st.maamar_id))}">
                  <div ${dirAttr} style="display:flex;justify-content:space-between;font-size:0.75rem;color:var(--brand-gold);font-weight:700;gap:0.5rem;flex-wrap:wrap;">
                    <span ${dirAttr}>${esc(dict.themeStepLabel(st.step, intToGematria(st.step), pRole))}</span>
                    <span ${dirAttr}>${esc(secLbl)} · ${esc(yrLbl)}</span>
                  </div>
                  <div dir="rtl" style="font-family:var(--font-makor);font-weight:700;font-size:1.02rem;margin:0.2rem 0;">
                    ${esc(te ? te.header_he : st.maamar_id)}
                  </div>
                  <div dir="rtl" style="font-family:var(--font-biur);font-size:0.92rem;color:var(--ink-secondary);">
                    ${esc(st.distinctive_angle_he)}
                  </div>
                </a>
              `;
            })
            .join("")}
        </div>
      </article>
    `
    )
    .join("");
}

/* ==========================================================================
   MODAL & EVENT BINDINGS
   ========================================================================== */

function renderProvenanceModal() {
  hideRtPopover();
  const m = state.manifest;
  if (!m) return;
  state.isProvenanceModalOpen = true;
  const dict = t();
  const dirAttr = uiDirAttr();
  const vs = m.verification_summary;
  const disclosureText = isEn()
    ? "Digital Study Edition: Synthesized titles, route-map introductions, difficulty maps, segment elucidations, indexes, and Chassidic parallels were authored with AI subagents and verified against a local Sefaria database by an isolated stateless Context-Free Verification Agent (Blind Mashgiach) calibrated with negative Canary Decoys. Any unconfirmed references are explicitly marked with ○."
    : m.provenance.ai_disclosure_he;

  const primarySourceLine = isEn()
    ? dict.modalPrimarySourceVal
    : `${m.provenance.primary_source} (${m.provenance.license_note})`;
  const nikudLine = isEn() ? dict.modalNikudVal : m.provenance.nikud_pipeline;

  const sourceLicenses = Array.isArray(m.provenance.source_licenses) ? m.provenance.source_licenses : [];
  const sourceLicensesHtml = sourceLicenses.length
    ? `
      <div style="margin:1rem 0;">
        <div ${dirAttr} style="font-weight:700;margin-bottom:0.45rem;">${esc(dict.modalSourceLicensesHeading)}</div>
        <div class="license-attribution-list">
          ${sourceLicenses
            .map((sl) => {
              const nm = isEn() ? sl.name_en || sl.name_he : sl.name_he || sl.name_en;
              const sum = isEn() ? sl.license_summary_en || sl.license_summary_he : sl.license_summary_he || sl.license_summary_en;
              const lUrl = safeHttpUrl(sl.license_url);
              const aUrl = safeHttpUrl(sl.attribution_url);
              const bkEntries = Object.entries(sl.license_breakdown || {});
              const bkHtml = bkEntries.length
                ? `<div class="license-breakdown-row" dir="ltr">${bkEntries
                    .map(([k, v]) => `<span class="source-license-chip">${esc(k)}: ${v.toLocaleString()}</span>`)
                    .join("")}</div>`
                : "";
              return `
                <div class="license-attribution-card" ${dirAttr}>
                  <div class="license-attribution-head">
                    <strong>${esc(nm)}</strong>
                    <span class="seg-role-tag">${esc(dict.modalSourceItemsCount(sl.item_count || 0))}</span>
                  </div>
                  <div class="license-attribution-summary">${esc(sum)}</div>
                  ${bkHtml}
                  <div class="license-attribution-links">
                    ${lUrl ? `<a class="ext-link" href="${esc(lUrl)}" target="_blank" rel="noopener">${esc(dict.licensePrefix)} ↗</a>` : ""}
                    ${aUrl ? `<a class="ext-link" href="${esc(aUrl)}" target="_blank" rel="noopener">${esc(nm)} ↗</a>` : ""}
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      </div>
    `
    : "";

  document.getElementById("modal-heading").textContent = dict.modalHeading;
  document.getElementById("modal-heading").setAttribute("dir", uiDir());
  state.activeModalType = "provenance";
  document.getElementById("modal-body").innerHTML = `
    <p ${dirAttr}>${esc(disclosureText)}</p>
    <div class="yesod-card" ${dirAttr} style="margin:1rem 0;">
      <strong>${esc(dict.modalSourceLicense)}</strong><br/>
      ${esc(primarySourceLine)}<br/>
      <strong>${esc(dict.modalNikudEngine)}</strong> ${esc(nikudLine)}
    </div>
    ${sourceLicensesHtml}
    <div class="hearot-two-col" ${dirAttr} style="margin-top:1rem;">
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statTotalMaamarim)}</strong> ${vs.total_maamarim}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statTotalSegments)}</strong> ${vs.total_segments}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statLocalDbSegs)}</strong> ${vs.local_db_indexed_segments.toLocaleString()}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statDetCitations)}</strong> ${vs.citations_verified_deterministic}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statBlindCitations)}</strong> ${vs.citations_verified_blind_agent}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statUnavailableCitations)}</strong> ${vs.citations_unconfirmed_marked ?? 0}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statBlindParallels)}</strong> ${vs.parallels_verified_blind_agent}${vs.parallels_tier1_iyun !== undefined ? ` (${vs.parallels_tier1_iyun} / ${vs.parallels_tier2_ayen_od || 0})` : ""}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statRejectedParallels)}</strong> ${vs.parallels_rejected_by_verifier}</div>
      <div class="heara-item" ${dirAttr}><strong>${esc(dict.statVerifiedThemes)}</strong> ${vs.themes_verified_blind_agent}</div>
    </div>
  `;
  document.getElementById("modal-backdrop").classList.remove("hidden");
  syncBodyScrollLock();
}

function closeProvenanceModalDom() {
  state.isProvenanceModalOpen = false;
  state.activeModalType = null;
  document.getElementById("modal-backdrop").classList.add("hidden");
  syncBodyScrollLock();
}

function closeActiveModal() {
  if (state.isProvenanceModalOpen) {
    router.navigate(getCurrentStateRoute({ modal: null }), { info: { preserveFocus: true } });
    return;
  }
  closeProvenanceModalDom();
}

function openModalShell(type, titleText) {
  state.activeModalType = type;
  const heading = document.getElementById("modal-heading");
  if (heading) {
    heading.textContent = titleText;
    heading.setAttribute("dir", uiDir());
  }
  document.getElementById("modal-backdrop")?.classList.remove("hidden");
  syncBodyScrollLock();
}

async function openSearchModal() {
  const dict = t();
  const dirAttr = uiDirAttr();
  openModalShell("search", dict.searchModalTitle);
  const body = document.getElementById("modal-body");
  body.innerHTML = `
    <input type="search" id="fulltext-search-input" class="search-modal-input" ${dirAttr} placeholder="${esc(dict.searchModalPlaceholder)}" autocomplete="off" />
    <div id="fulltext-search-status" class="toc-meta-mini" ${dirAttr} style="margin-bottom:0.65rem;"></div>
    <div id="fulltext-search-results" class="search-results-list"></div>
  `;
  const input = document.getElementById("fulltext-search-input");
  const statusEl = document.getElementById("fulltext-search-status");
  const resultsEl = document.getElementById("fulltext-search-results");
  setTimeout(() => input?.focus(), 40);

  let corpusReady = false;
  const runSearch = () => {
    const rawQ = (input?.value || "").trim();
    if (rawQ.length < 2) {
      resultsEl.innerHTML = "";
      statusEl.textContent = "";
      return;
    }
    const matches = [];
    for (const entry of state.flatTocList) {
      const m = state.maamarCache[entry.maamar_id];
      if (!m) continue;
      for (const seg of m.segments || []) {
        const rawText = seg.source_raw || "";
        const hitInfo = findFullTextMatch(rawText, rawQ);
        if (hitInfo) {
          const start = Math.max(0, hitInfo.matchStart - 45);
          const end = Math.min(rawText.length, hitInfo.matchEnd + 75);
          const before = stripDiacriticsOnly(rawText.slice(start, hitInfo.matchStart));
          const hit = stripDiacriticsOnly(rawText.slice(hitInfo.matchStart, hitInfo.matchEnd));
          const after = stripDiacriticsOnly(rawText.slice(hitInfo.matchEnd, end));
          matches.push({
            score: hitInfo.score,
            maamarId: m.maamar_id,
            titleHe: m.title.header_he,
            segIndex: seg.seg_index,
            snippetHtml: `${start > 0 ? "..." : ""}${esc(before)}<mark>${esc(hit)}</mark>${esc(after)}${end < rawText.length ? "..." : ""}`,
          });
        }
      }
    }
    matches.sort((a, b) => b.score - a.score);
    const topMatches = matches.slice(0, 80);
    statusEl.textContent = topMatches.length ? t().searchResultCount(topMatches.length) : t().searchNoResults;
    resultsEl.innerHTML = topMatches
      .map(
        (r) => `
      <a class="search-result-card" href="${esc(buildMaamarUrl(r.maamarId, { seg: r.segIndex }))}" data-search-jump="1">
        <div class="search-result-meta" dir="rtl">${esc(r.titleHe)} · ${isEn() ? `Seg. ${r.segIndex}` : intToGematria(r.segIndex)}</div>
        <div class="search-result-snippet" dir="rtl">${r.snippetHtml}</div>
      </a>
    `
      )
      .join("");
  };

  input?.addEventListener("input", () => {
    if (corpusReady) runSearch();
  });

  const missing = state.flatTocList.filter((e) => !state.maamarCache[e.maamar_id]);
  if (missing.length) {
    let done = 0;
    const total = missing.length;
    statusEl.textContent = dict.searchLoadingCorpus(done, total);
    let idx = 0;
    const worker = async () => {
      while (idx < missing.length) {
        const entry = missing[idx++];
        state.maamarCache[entry.maamar_id] = await loadData(entry.shard_path);
        done++;
        if (done % 12 === 0 || done === total) {
          statusEl.textContent = dict.searchLoadingCorpus(done, total);
        }
      }
    };
    await Promise.all(Array.from({ length: 12 }, worker));
  }
  corpusReady = true;
  statusEl.textContent = "";
  if ((input?.value || "").trim().length >= 2) {
    runSearch();
  }
}

function openPrintModal() {
  const dict = t();
  const dirAttr = uiDirAttr();
  openModalShell("print", dict.printModalTitle);
  const body = document.getElementById("modal-body");
  body.innerHTML = `
    <div class="print-options-list" ${dirAttr}>
      <label class="print-opt-item"><input type="checkbox" id="popt-mavo" checked /> ${esc(dict.printOptMavo)}</label>
      <label class="print-opt-item"><input type="checkbox" id="popt-glosses" checked /> ${esc(dict.printOptGlosses)}</label>
      <label class="print-opt-item"><input type="checkbox" id="popt-hearot" checked /> ${esc(dict.printOptHearot)}</label>
      <label class="print-opt-item"><input type="checkbox" id="popt-iyunim" checked /> ${esc(dict.printOptIyunim)}</label>
      <label class="print-opt-item"><input type="checkbox" id="popt-notes" checked /> ${esc(dict.printOptNotes)}</label>
      <label class="print-opt-item"><input type="checkbox" id="popt-twocol" /> ${esc(dict.printOptTwoCol)}</label>
    </div>
    <button type="button" id="btn-confirm-print" class="kinyan-reveal-btn">${esc(dict.printDoBtn)}</button>
  `;
  document.getElementById("btn-confirm-print")?.addEventListener("click", () => {
    const b = document.body;
    b.classList.toggle("print-no-mavo", !document.getElementById("popt-mavo")?.checked);
    b.classList.toggle("print-no-glosses", !document.getElementById("popt-glosses")?.checked);
    b.classList.toggle("print-no-hearot", !document.getElementById("popt-hearot")?.checked);
    b.classList.toggle("print-no-iyunim", !document.getElementById("popt-iyunim")?.checked);
    b.classList.toggle("print-no-notes", !document.getElementById("popt-notes")?.checked);
    b.classList.toggle("print-two-col", Boolean(document.getElementById("popt-twocol")?.checked));
    closeProvenanceModalDom();
    setTimeout(() => window.print(), 60);
  });
}

function openShortcutsModal() {
  const dict = t();
  const dirAttr = uiDirAttr();
  openModalShell("shortcuts", dict.shortcutsModalTitle);
  const rows = isEn()
    ? [
        ["Ctrl/Cmd + K", "Full-Text Corpus Search"],
        ["/", "Focus Table of Contents Search"],
        ["F", "Toggle Focus Mode (Collapse ToC)"],
        ["J / K", "Next / Previous Segment"],
        ["Shift + ← / →", "Next / Previous Maamar"],
        ["[ / ]", "Previous / Next Citation"],
        ["V", "Reveal Next Segment (Kinyan Mode)"],
        ["N / P", "Toggle Nikud / Punctuation"],
        ["T / L", "Cycle Theme / Switch UI Language"],
        ["R", "Report a Mistake / Review Queue"],
        ["?", "Show Keyboard Shortcuts"],
      ]
    : [
        ["Ctrl/Cmd + K", "חיפוש מלא בגוף הספר"],
        ["/", "מיקוד בחיפוש תוכן העניינים"],
        ["F", "מצב מיקוד (הסתרת תוכן העניינים)"],
        ["J / K", "קטע הבא / קטע קודם"],
        ["Shift + ← / →", "מאמר הבא / מאמר קודם"],
        ["[ / ]", "מראה מקום קודם / הבא"],
        ["V", "חשיפת הקטע הבא (מצב קנין)"],
        ["N / P", "הצג/הסתר ניקוד / פיסוק"],
        ["T / L", "החלף ערכת צבעים / שפת ממשק"],
        ["R", "דיווח על שגיאה / רשימת תיקונים"],
        ["?", "הצג קיצורי מקלדת"],
      ];
  document.getElementById("modal-body").innerHTML = `
    <div class="shortcuts-grid" ${dirAttr}>
      ${rows.map(([k, lbl]) => `<div class="shortcut-row"><span>${esc(lbl)}</span><kbd class="shortcut-kbd" dir="ltr">${esc(k)}</kbd></div>`).join("")}
    </div>
  `;
}

function renderStudyHubBody() {
  const dict = t();
  const dirAttr = uiDirAttr();
  const body = document.getElementById("modal-body");
  if (!body) return;

  const tabs = [
    ["bookmarks", `${dict.studyTabBookmarks} (${getBookmarks().length})`],
    ["notes", `${dict.studyTabNotes} (${Object.keys(getAllNotes()).length})`],
    ["learned", `${dict.studyTabLearned} (${getLearnedSet().size}/${state.flatTocList.length})`],
    ["backup", dict.studyTabBackup],
  ];

  let contentHtml = "";
  if (state.studyHubTab === "bookmarks") {
    const bms = getBookmarks();
    contentHtml = bms.length
      ? bms
          .map(
            (b) => `
          <a class="search-result-card" href="${esc(buildMaamarUrl(b.maamarId, { seg: b.segIndex, sub: b.subIndex }))}" data-study-jump="1">
            <div class="search-result-meta" dir="rtl">${esc(b.titleHe || b.maamarId)} · ${isEn() ? `Seg. ${b.segIndex}` : intToGematria(b.segIndex)}</div>
            ${b.snippetHe ? `<div class="search-result-snippet" dir="rtl">${esc(b.snippetHe)}</div>` : ""}
          </a>`
          )
          .join("")
      : `<p ${dirAttr} style="color:var(--ink-muted);">${isEn() ? "No bookmarks yet." : "אין סימניות שמורות עדיין."}</p>`;
  } else if (state.studyHubTab === "notes") {
    const notes = Object.values(getAllNotes()).sort((a, b) => (b.updatedAt || "").localeCompare(a.updatedAt || ""));
    contentHtml = notes.length
      ? notes
          .map(
            (n) => `
          <a class="search-result-card" href="${esc(buildMaamarUrl(n.maamarId, { seg: n.segIndex }))}" data-study-jump="1">
            <div class="search-result-meta" dir="rtl">${esc(n.titleHe || n.maamarId)} · ${isEn() ? `Seg. ${n.segIndex}` : intToGematria(n.segIndex)}</div>
            <div class="search-result-snippet" dir="rtl">${esc(n.text)}</div>
          </a>`
          )
          .join("")
      : `<p ${dirAttr} style="color:var(--ink-muted);">${isEn() ? "No personal notes yet." : "אין הערות אישיות עדיין."}</p>`;
  } else if (state.studyHubTab === "learned") {
    const learned = getLearnedSet();
    const pct = state.flatTocList.length ? Math.round((learned.size / state.flatTocList.length) * 100) : 0;
    contentHtml = `
      <div class="yesod-card" ${dirAttr} style="margin-bottom:0.85rem;">
        <strong>${learned.size} / ${state.flatTocList.length} (${pct}%)</strong>
      </div>
      <div class="search-results-list">
        ${Array.from(learned)
          .map((id) => {
            const e = state.tocById[id];
            return e
              ? `<a class="search-result-card" href="${esc(buildMaamarUrl(id))}" data-study-jump="1"><div class="search-result-meta" dir="rtl">✓ ${esc(e.header_he)}</div></a>`
              : "";
          })
          .join("")}
      </div>
    `;
  } else {
    contentHtml = `
      <div style="display:flex;flex-direction:column;gap:0.7rem;" ${dirAttr}>
        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
          <button type="button" id="btn-export-study" class="subtle-btn">${esc(dict.exportJsonBtn)}</button>
          <label class="subtle-btn" style="cursor:pointer;">
            ${esc(dict.importJsonBtn)}
            <input type="file" id="input-import-study" accept="application/json" style="display:none;" />
          </label>
        </div>
        <button type="button" id="btn-cache-offline" class="kinyan-reveal-btn">${esc(dict.cacheOfflineBtn)}</button>
        <div id="offline-cache-status" class="toc-meta-mini"></div>
      </div>
    `;
  }

  body.innerHTML = `
    <div class="study-hub-tabs" role="tablist" ${dirAttr}>
      ${tabs
        .map(
          ([key, lbl]) =>
            `<button type="button" class="prefs-opt-btn${state.studyHubTab === key ? " active" : ""}" role="tab" aria-selected="${state.studyHubTab === key}" data-study-tab="${key}">${esc(lbl)}</button>`
        )
        .join("")}
    </div>
    <div class="search-results-list">${contentHtml}</div>
  `;

  body.querySelectorAll("[data-study-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.studyHubTab = btn.dataset.studyTab;
      renderStudyHubBody();
    });
  });

  document.getElementById("btn-export-study")?.addEventListener("click", () => {
    const blob = new Blob([exportStudyData()], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `shem-mishmuel-study-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  });

  document.getElementById("input-import-study")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      importStudyData(await file.text());
      renderStudyHubBody();
      renderToc();
      if (state.currentMaamar) renderSeferSheet();
      showToast("✓");
    } catch {
      showToast("Invalid JSON");
    }
  });

  document.getElementById("btn-cache-offline")?.addEventListener("click", async () => {
    const loaders = Object.values(DATA_MODULES);
    let done = 0;
    const total = loaders.length;
    const setStatus = (msg) => {
      const el = document.getElementById("offline-cache-status");
      if (el) el.textContent = msg;
    };
    setStatus(dict.cacheOfflineProgress(0, total));
    let idx = 0;
    const worker = async () => {
      while (idx < loaders.length) {
        const load = loaders[idx++];
        try {
          await load();
        } catch {
          // ignore individual failures
        }
        done++;
        if (done % 15 === 0 || done === total) {
          setStatus(done >= total ? dict.cacheOfflineDone : dict.cacheOfflineProgress(done, total));
        }
      }
    };
    await Promise.all(Array.from({ length: 12 }, worker));
    const loadedAssets = performance
      .getEntriesByType("resource")
      .map((e) => e.name)
      .filter((u) => u.startsWith(`${window.location.origin}/assets/`));
    await Promise.all(loadedAssets.map((u) => fetch(u).catch(() => {})));
    setStatus(dict.cacheOfflineDone);
  });
}

function openStudyHubModal() {
  openModalShell("study", t().studyHubTitle);
  renderStudyHubBody();
}

let pendingSelectionCapture = null;

function detectSelectionContainer(node) {
  const el = node?.nodeType === 3 ? node.parentElement : node;
  if (!el || typeof el.closest !== "function") {
    return { containerEl: null, containerType: "page" };
  }
  const checks = [
    [".makor-passage", "makor"],
    [".para-margin-gloss", "margin_gloss"],
    [".mavo-box", "mavo"],
    [".iyun-card", "iyun"],
    [".heara-item", "hearot"],
    ["#drawer-body", "drawer"],
    [".segment-block[data-seg]", "segment"],
  ];
  for (const [sel, kind] of checks) {
    const match = el.closest(sel);
    if (match) return { containerEl: match, containerType: kind };
  }
  return { containerEl: el, containerType: "page" };
}

function captureDomSelection() {
  if (typeof window === "undefined" || typeof window.getSelection !== "function") return null;
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return null;
  const rawSelStr = sel.toString().trim();
  if (!rawSelStr) return null;

  const range = sel.getRangeAt(0);
  const commonEl =
    range.commonAncestorContainer?.nodeType === 3
      ? range.commonAncestorContainer.parentElement
      : range.commonAncestorContainer;
  if (!commonEl || commonEl.closest?.("#modal-card, input, textarea, select")) {
    return null;
  }

  const { containerEl, containerType } = detectSelectionContainer(commonEl);
  let charStart = null;
  let charEnd = null;
  let selectedText = rawSelStr;
  let prefix = null;
  let suffix = null;
  let occurrenceIndex = null;
  let occurrenceTotal = null;

  if (containerEl) {
    const walker = document.createTreeWalker(containerEl, NodeFilter.SHOW_TEXT);
    let containerText = "";
    let rawStart = null;
    let rawEnd = null;
    let lastInsideEnd = null;
    let node;
    while ((node = walker.nextNode())) {
      const parentEl = node.parentElement;
      if (parentEl?.closest?.(".cit-sup, .rt-inline-exp, .typo-inline-sugg, [aria-hidden='true']")) {
        continue;
      }
      const val = node.nodeValue || "";
      const nodeStart = containerText.length;
      const nodeEnd = nodeStart + val.length;

      if (node === range.startContainer) {
        rawStart = nodeStart + Math.min(val.length, Math.max(0, range.startOffset));
      } else if (rawStart === null) {
        try {
          if (range.comparePoint(node, 0) >= 0) rawStart = nodeStart;
        } catch {
          // ignore range boundary errors
        }
      }

      if (node === range.endContainer) {
        rawEnd = nodeStart + Math.min(val.length, Math.max(0, range.endOffset));
      } else if (rawEnd === null) {
        try {
          if (range.comparePoint(node, val.length) <= 0) {
            lastInsideEnd = nodeEnd;
          }
        } catch {
          // ignore range boundary errors
        }
      }

      containerText += val;
    }
    if (rawEnd === null && lastInsideEnd !== null) {
      rawEnd = lastInsideEnd;
    }

    if (rawStart !== null && rawEnd !== null && rawEnd > rawStart) {
      const slice = containerText.slice(rawStart, rawEnd);
      const trimmed = slice.trim();
      if (trimmed) {
        const leadWs = slice.length - slice.trimStart().length;
        const trailWs = slice.length - slice.trimEnd().length;
        charStart = rawStart + leadWs;
        charEnd = rawEnd - trailWs;
        selectedText = containerText.slice(charStart, charEnd);
        prefix = containerText.slice(Math.max(0, charStart - 28), charStart).replace(/\s+/g, " ").trim() || null;
        suffix = containerText.slice(charEnd, charEnd + 28).replace(/\s+/g, " ").trim() || null;

        let total = 0;
        let foundIdx = null;
        let searchPos = 0;
        while (searchPos <= containerText.length - selectedText.length) {
          const hit = containerText.indexOf(selectedText, searchPos);
          if (hit < 0) break;
          total++;
          if (hit === charStart) foundIdx = total;
          searchPos = hit + Math.max(1, selectedText.length);
        }
        if (total > 0) {
          occurrenceTotal = total;
          occurrenceIndex = foundIdx || 1;
        }
      }
    }
  }

  const anchorEl =
    range.startContainer?.nodeType === 3 ? range.startContainer.parentElement : range.startContainer;
  const segEl = anchorEl?.closest?.(".segment-block[data-seg]") || commonEl.closest?.(".segment-block[data-seg]");
  const subEl = anchorEl?.closest?.(".sub-segment-block[data-sub]") || commonEl.closest?.(".sub-segment-block[data-sub]");
  const isReader = state.activeView === "reader" && Boolean(state.currentMaamar);
  const segIndex = segEl ? Number(segEl.dataset.seg) || null : isReader ? state.currentSegIndex || null : null;
  const subIndex = subEl ? Number(subEl.dataset.sub) || null : isReader ? state.currentSubSegIndex || null : null;

  let rawCharStart = null;
  let rawCharEnd = null;
  if (isReader && segIndex && containerType === "makor") {
    const seg = (state.currentMaamar.segments || []).find((s) => s.seg_index === segIndex);
    if (seg?.source_raw) {
      const sub =
        subIndex && Array.isArray(seg.editorial?.sub_segments)
          ? seg.editorial.sub_segments.find((x) => x.sub_index === subIndex)
          : null;
      if (sub) {
        const mapped = locateSelectionInSource(
          seg.source_raw.slice(sub.raw_start, sub.raw_end),
          selectedText,
          { prefix: prefix || "", suffix: suffix || "", occurrenceIndex }
        );
        if (mapped) {
          rawCharStart = sub.raw_start + mapped.rawCharStart;
          rawCharEnd = sub.raw_start + mapped.rawCharEnd;
        }
      } else {
        const mapped = locateSelectionInSource(seg.source_raw, selectedText, {
          prefix: prefix || "",
          suffix: suffix || "",
          occurrenceIndex,
        });
        if (mapped) {
          rawCharStart = mapped.rawCharStart;
          rawCharEnd = mapped.rawCharEnd;
        }
      }
    }
  }

  const urlPath =
    isReader && segIndex
      ? buildMaamarUrl(state.currentMaamar.maamar_id, { seg: segIndex, sub: subIndex })
      : window.location.pathname + window.location.search;

  return {
    selectedText,
    location: {
      view: state.activeView || "reader",
      urlPath,
      maamarId: isReader ? state.currentMaamar?.maamar_id || null : null,
      maamarHeaderHe: isReader ? state.currentMaamar?.title?.header_he || null : null,
      segIndex,
      subIndex,
      targetType: "selection",
      containerType,
      charStart,
      charEnd,
      rawCharStart,
      rawCharEnd,
      occurrenceIndex,
      occurrenceTotal,
      prefix,
      suffix,
    },
  };
}

function consumeActiveSelection() {
  const live = captureDomSelection();
  if (live) {
    pendingSelectionCapture = null;
    return live;
  }
  if (pendingSelectionCapture && Date.now() - pendingSelectionCapture.ts < 2000) {
    const cached = pendingSelectionCapture.data;
    pendingSelectionCapture = null;
    return cached;
  }
  pendingSelectionCapture = null;
  return null;
}

function inferCategoryFromContainerType(containerType) {
  if (containerType === "margin_gloss") return "gloss";
  if (containerType === "iyun") return "parallel";
  if (containerType === "hearot") return "citation";
  return "nikud";
}

function syncMistakeCountBadge() {
  const badge = document.getElementById("mistakes-count-badge");
  if (!badge) return;
  const count = getMistakeCount();
  badge.textContent = String(count);
  badge.classList.toggle("hidden", count === 0);
}

function inferOpenDrawerMistakeDefaults() {
  if (state.activeDrawerCit) {
    const cit = state.activeDrawerCit;
    const activeAnchor =
      state.activeDrawerAnchorIdx > 0 && cit.extra_anchors?.[state.activeDrawerAnchorIdx - 1]
        ? cit.extra_anchors[state.activeDrawerAnchorIdx - 1]
        : cit.source_anchor;
    return {
      category: "citation",
      selectedText: (activeAnchor?.exact_text || "").trim(),
      location: {
        targetType: "citation",
        targetId: cit.citation_id || null,
        targetRef: formatRefUi(cit.sefaria_ref, cit.display_ref_he) || null,
        segIndex: Number(cit.seg_index) || state.currentSegIndex || null,
      },
    };
  }
  if (state.activeDrawerParallel) {
    const par = state.activeDrawerParallel;
    return {
      category: "parallel",
      selectedText: (par.target_excerpt_he || "").slice(0, 140).trim(),
      location: {
        targetType: "parallel",
        targetId: par.parallel_id || null,
        targetRef: formatRefUi(par.sefaria_ref, par.display_ref_he) || null,
        segIndex: Number(par.seg_index) || state.currentSegIndex || null,
      },
    };
  }
  if (state.activeDrawerSelfRef) {
    const sr = state.activeDrawerSelfRef;
    return {
      category: "parallel",
      selectedText: (sr.source_anchor?.exact_text || "").trim(),
      location: {
        targetType: "selfref",
        targetId: sr.self_ref_id || null,
        targetRef: sr.display_ref_he || sr.target_unit_ref || null,
        segIndex: Number(sr.seg_index) || state.currentSegIndex || null,
      },
    };
  }
  return null;
}

function buildCurrentMistakeLocation(overrides = {}) {
  const isReader = state.activeView === "reader" && Boolean(state.currentMaamar);
  const segIndex = overrides.segIndex !== undefined
    ? overrides.segIndex
    : isReader
      ? state.currentSegIndex || null
      : null;
  const subIndex = overrides.subIndex !== undefined
    ? overrides.subIndex
    : isReader
      ? state.currentSubSegIndex || null
      : null;
  const base = {
    view: state.activeView || "reader",
    urlPath: window.location.pathname + window.location.search,
    maamarId: isReader ? state.currentMaamar?.maamar_id || null : null,
    maamarHeaderHe: isReader ? state.currentMaamar?.title?.header_he || null : null,
    segIndex,
    subIndex,
    targetType: isReader && segIndex ? "segment" : "page",
    targetId: null,
    targetRef: null,
    targetSnippet: null,
  };
  return { ...base, ...overrides };
}

function formatMistakeLocationSummary(loc = {}) {
  if (loc.maamarId) {
    const segLabel = loc.segIndex
      ? isEn()
        ? `Seg. ${loc.segIndex}${loc.subIndex ? `.${loc.subIndex}` : ""}`
        : `אות ${intToGematria(loc.segIndex)}${loc.subIndex ? ` · ${loc.subIndex}` : ""}`
      : "";
    return [loc.maamarHeaderHe || loc.maamarId, segLabel].filter(Boolean).join(" · ");
  }
  const viewNames = isEn()
    ? { reader: "Sefer Reader", topics: "Topics & Questions", sources: "Source Index", themes: "Thematic Pathways" }
    : { reader: "עיון בספר", topics: "מפתח נושאים וקושיות", sources: "מפתח מראי מקומות", themes: "חבורות ונושאים משותפים" };
  return viewNames[loc.view] || loc.view || (isEn() ? "Current Page" : "עמוד נוכחי");
}

function renderMistakeModalBody() {
  const dict = t();
  const dirAttr = uiDirAttr();
  const heading = document.getElementById("modal-heading");
  if (heading) {
    heading.textContent = dict.mistakesModalTitle;
    heading.setAttribute("dir", uiDir());
  }
  const body = document.getElementById("modal-body");
  if (!body) return;

  const allMistakes = getMistakes();
  if (!state.mistakeDraft) {
    state.mistakeDraft = {
      editingId: null,
      category: "nikud",
      selectedText: "",
      context: "",
      location: buildCurrentMistakeLocation(),
    };
  }

  const isEditing = Boolean(state.mistakeDraft.editingId);
  const reportTabLabel = isEditing ? dict.mistakesTabEdit : dict.mistakesTabReport;
  const tabs = [
    ["report", reportTabLabel],
    ["queue", `${dict.mistakesTabQueue} (${allMistakes.length})`],
  ];

  let contentHtml = "";
  if (state.mistakeModalTab === "report") {
    const draft = state.mistakeDraft;
    const loc = draft.location || buildCurrentMistakeLocation();
    const locSummary = formatMistakeLocationSummary(loc);
    const targetBits = [loc.targetType, loc.containerType, loc.targetRef, loc.targetId].filter(Boolean);
    if (loc.charStart !== null && loc.charStart !== undefined && loc.charEnd !== null && loc.charEnd !== undefined) {
      targetBits.push(`offset ${loc.charStart}–${loc.charEnd}`);
    }
    if (
      loc.rawCharStart !== null &&
      loc.rawCharStart !== undefined &&
      loc.rawCharEnd !== null &&
      loc.rawCharEnd !== undefined
    ) {
      targetBits.push(`raw ${loc.rawCharStart}–${loc.rawCharEnd}`);
    }
    if (loc.occurrenceIndex && loc.occurrenceTotal) {
      targetBits.push(`#${loc.occurrenceIndex}/${loc.occurrenceTotal}`);
    }
    const aroundLine =
      loc.prefix || loc.suffix
        ? `${loc.prefix ? `…${loc.prefix} ` : ""}[${draft.selectedText || "…"}]${loc.suffix ? ` ${loc.suffix}…` : ""}`
        : "";
    contentHtml = `
      <form id="mistake-report-form" class="mistake-form" ${dirAttr}>
        <div class="mistake-location-card" ${dirAttr}>
          <div class="mistake-location-title">${esc(dict.mistakeLocationLabel)}</div>
          <div class="mistake-location-summary" dir="rtl">${esc(locSummary)}</div>
          ${
            targetBits.length || loc.targetSnippet
              ? `<div class="mistake-location-meta" ${dirAttr}>
                   ${targetBits.map((b) => `<span class="chain-chip" dir="auto">${esc(b)}</span>`).join("")}
                   ${loc.targetSnippet ? `<span class="chain-chip" dir="rtl">${esc(loc.targetSnippet)}</span>` : ""}
                 </div>`
              : ""
          }
          ${
            aroundLine
              ? `<div class="mistake-item-target" dir="rtl" style="margin-top:0.35rem;">${esc(aroundLine)}</div>`
              : ""
          }
        </div>

        <fieldset class="mistake-category-fieldset" ${dirAttr}>
          <legend class="mistake-field-label">${esc(dict.mistakeCategoryLabel)}</legend>
          <div class="mistake-category-grid">
            ${MISTAKE_CATEGORIES.map((cat) => {
              const checked = draft.category === cat.id;
              const lbl = isEn() ? cat.labelEn : cat.labelHe;
              return `
                <label class="mistake-cat-pill${checked ? " active" : ""}">
                  <input type="radio" class="sr-only" name="mistake-category" value="${esc(cat.id)}"${checked ? " checked" : ""} />
                  <span>${esc(lbl)}</span>
                </label>
              `;
            }).join("")}
          </div>
        </fieldset>

        <div class="mistake-field-group" ${dirAttr}>
          <label class="mistake-field-label" for="mistake-selected-input">${esc(dict.mistakeSelectedTextLabel)}</label>
          <textarea id="mistake-selected-input" class="mistake-textarea" rows="2" dir="auto" placeholder="${esc(dict.mistakeSelectedTextPlaceholder)}">${esc(draft.selectedText || "")}</textarea>
        </div>

        <div class="mistake-field-group" ${dirAttr}>
          <label class="mistake-field-label" for="mistake-context-input">${esc(dict.mistakeContextLabel)}</label>
          <textarea id="mistake-context-input" class="mistake-textarea" rows="3" dir="auto" placeholder="${esc(dict.mistakeContextPlaceholder)}">${esc(draft.context || "")}</textarea>
        </div>

        <div class="mistake-form-actions" ${dirAttr}>
          <button type="submit" class="kinyan-reveal-btn">${esc(isEditing ? dict.mistakeUpdateBtn : dict.mistakeSubmitBtn)}</button>
          ${
            isEditing
              ? `<button type="button" id="btn-cancel-mistake-edit" class="subtle-btn">${esc(dict.cancelBtn)}</button>`
              : ""
          }
        </div>
      </form>
    `;
  } else {
    const presentCats = new Set(allMistakes.map((m) => m.category));
    if (state.mistakeFilterCategory !== "all" && !presentCats.has(state.mistakeFilterCategory)) {
      state.mistakeFilterCategory = "all";
    }
    const visibleMistakes =
      state.mistakeFilterCategory === "all"
        ? allMistakes
        : allMistakes.filter((m) => m.category === state.mistakeFilterCategory);

    if (!allMistakes.length) {
      contentHtml = `
        <div class="mistake-empty-box" ${dirAttr}>
          <p>${esc(dict.mistakeEmptyState)}</p>
          <div class="mistake-export-bar" ${dirAttr}>
            <button type="button" id="btn-mistake-start-report" class="kinyan-reveal-btn">${esc(dict.mistakesTabReport)}</button>
            <label class="subtle-btn" style="cursor:pointer;">
              ${esc(dict.mistakeImportJsonBtn)}
              <input type="file" id="input-import-mistakes" accept="application/json" style="display:none;" />
            </label>
          </div>
        </div>
      `;
    } else {
      const catCounts = {};
      for (const m of allMistakes) {
        catCounts[m.category] = (catCounts[m.category] || 0) + 1;
      }
      contentHtml = `
        <div class="mistake-export-bar" ${dirAttr}>
          <button type="button" id="btn-copy-mistakes-prompt" class="kinyan-reveal-btn">${esc(dict.mistakeCopyPromptBtn(visibleMistakes.length))}</button>
          <button type="button" id="btn-copy-mistakes-json" class="subtle-btn">${esc(dict.mistakeCopyJsonBtn)}</button>
          <button type="button" id="btn-export-mistakes-json" class="subtle-btn">${esc(dict.mistakeExportJsonBtn)}</button>
          <label class="subtle-btn" style="cursor:pointer;">
            ${esc(dict.mistakeImportJsonBtn)}
            <input type="file" id="input-import-mistakes" accept="application/json" style="display:none;" />
          </label>
          <button type="button" id="btn-clear-mistakes" class="subtle-btn mistake-danger-btn">${esc(dict.mistakeClearAllBtn)}</button>
        </div>

        ${
          state.mistakeConfirmClear
            ? `<div class="mistake-confirm-bar" ${dirAttr}>
                 <span>${esc(dict.mistakeClearConfirmPrompt(allMistakes.length))}</span>
                 <div class="mistake-confirm-actions">
                   <button type="button" id="btn-confirm-clear-mistakes" class="subtle-btn mistake-danger-btn">${esc(dict.mistakeClearConfirmBtn)}</button>
                   <button type="button" id="btn-cancel-clear-mistakes" class="subtle-btn">${esc(dict.cancelBtn)}</button>
                 </div>
               </div>`
            : ""
        }

        ${
          Object.keys(catCounts).length >= 2
            ? `<div class="mistake-filter-row" ${dirAttr}>
                 <button type="button" class="prefs-opt-btn${state.mistakeFilterCategory === "all" ? " active" : ""}" data-mistake-filter="all">${esc(dict.mistakeFilterAll)} (${allMistakes.length})</button>
                 ${MISTAKE_CATEGORIES.filter((c) => catCounts[c.id])
                   .map(
                     (c) =>
                       `<button type="button" class="prefs-opt-btn${state.mistakeFilterCategory === c.id ? " active" : ""}" data-mistake-filter="${esc(c.id)}">${esc(isEn() ? c.labelEn : c.labelHe)} (${catCounts[c.id]})</button>`
                   )
                   .join("")}
               </div>`
            : ""
        }

        <div class="mistake-items-list">
          ${visibleMistakes
            .map((item) => {
              const catLabel = getMistakeCategoryLabel(item.category, state.uiLang);
              const locSummary = formatMistakeLocationSummary(item.location);
              const ts = (item.createdAt || "").slice(0, 16).replace("T", " ");
              const itemLoc = item.location || {};
              const metaParts = [itemLoc.targetRef, itemLoc.targetId].filter(Boolean);
              if (
                itemLoc.charStart !== null &&
                itemLoc.charStart !== undefined &&
                itemLoc.charEnd !== null &&
                itemLoc.charEnd !== undefined
              ) {
                metaParts.push(`offset ${itemLoc.charStart}–${itemLoc.charEnd}`);
              }
              if (
                itemLoc.rawCharStart !== null &&
                itemLoc.rawCharStart !== undefined &&
                itemLoc.rawCharEnd !== null &&
                itemLoc.rawCharEnd !== undefined
              ) {
                metaParts.push(`raw ${itemLoc.rawCharStart}–${itemLoc.rawCharEnd}`);
              }
              if (itemLoc.occurrenceIndex && itemLoc.occurrenceTotal) {
                metaParts.push(`#${itemLoc.occurrenceIndex}/${itemLoc.occurrenceTotal}`);
              }
              const targetMeta = metaParts.join(" · ");
              return `
                <article class="mistake-item-card" ${dirAttr}>
                  <div class="mistake-item-header">
                    <div class="mistake-item-badges">
                      <span class="mistake-cat-badge">${esc(catLabel)}</span>
                      ${ts ? `<span class="mistake-item-time" dir="ltr">${esc(ts)}</span>` : ""}
                    </div>
                    <div class="mistake-item-actions">
                      <button type="button" class="seg-tool-btn" data-edit-mistake="${esc(item.id)}" aria-label="${esc(dict.mistakeEditBtn)}">${esc(dict.mistakeEditBtn)}</button>
                      <button type="button" class="seg-tool-btn mistake-danger-btn" data-delete-mistake="${esc(item.id)}" aria-label="${esc(dict.deleteBtn)}">${esc(dict.deleteBtn)}</button>
                    </div>
                  </div>
                  ${
                    item.location?.urlPath
                      ? `<a class="mistake-item-loc" href="${esc(item.location.urlPath)}" data-mistake-jump="1" dir="rtl">${esc(locSummary)}</a>`
                      : `<div class="mistake-item-loc" dir="rtl">${esc(locSummary)}</div>`
                  }
                  ${targetMeta ? `<div class="mistake-item-target" dir="auto">${esc(targetMeta)}</div>` : ""}
                  ${item.selectedText ? `<div class="mistake-item-quote" dir="rtl">“${esc(item.selectedText)}”</div>` : ""}
                  ${item.context ? `<div class="mistake-item-context" dir="auto">${esc(item.context)}</div>` : ""}
                </article>
              `;
            })
            .join("")}
        </div>
      `;
    }
  }

  body.innerHTML = `
    <div class="study-hub-tabs" role="tablist" ${dirAttr}>
      ${tabs
        .map(
          ([key, lbl]) =>
            `<button type="button" class="prefs-opt-btn${state.mistakeModalTab === key ? " active" : ""}" role="tab" aria-selected="${state.mistakeModalTab === key}" data-mistake-tab="${key}">${esc(lbl)}</button>`
        )
        .join("")}
    </div>
    ${contentHtml}
  `;

  body.querySelectorAll("[data-mistake-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.mistakeModalTab = btn.dataset.mistakeTab;
      state.mistakeConfirmClear = false;
      renderMistakeModalBody();
    });
  });

  if (state.mistakeModalTab === "report") {
    body.querySelectorAll('input[name="mistake-category"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        if (!state.mistakeDraft) return;
        state.mistakeDraft.category = radio.value;
        body.querySelectorAll(".mistake-cat-pill").forEach((pill) => {
          const inp = pill.querySelector('input[name="mistake-category"]');
          pill.classList.toggle("active", Boolean(inp?.checked));
        });
      });
    });

    const selInput = document.getElementById("mistake-selected-input");
    selInput?.addEventListener("input", () => {
      if (state.mistakeDraft) state.mistakeDraft.selectedText = selInput.value;
    });

    const ctxInput = document.getElementById("mistake-context-input");
    ctxInput?.addEventListener("input", () => {
      if (state.mistakeDraft) state.mistakeDraft.context = ctxInput.value;
    });
    ctxInput?.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        document.getElementById("mistake-report-form")?.requestSubmit();
      }
    });

    document.getElementById("mistake-report-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const draft = state.mistakeDraft || {};
      const cat =
        body.querySelector('input[name="mistake-category"]:checked')?.value ||
        draft.category ||
        "other";
      const selectedText = selInput?.value ?? draft.selectedText ?? "";
      const context = ctxInput?.value ?? draft.context ?? "";
      if (draft.editingId) {
        updateMistake(draft.editingId, { category: cat, selectedText, context });
        showToast(t().mistakeUpdatedToast);
      } else {
        addMistake({
          category: cat,
          selectedText,
          context,
          location: draft.location || buildCurrentMistakeLocation(),
        });
        showToast(t().mistakeSavedToast(getMistakeCount()));
      }
      state.mistakeDraft = {
        editingId: null,
        category: "nikud",
        selectedText: "",
        context: "",
        location: buildCurrentMistakeLocation(),
      };
      state.mistakeModalTab = "queue";
      syncMistakeCountBadge();
      if (state.currentMaamar) renderSeferSheet();
      renderMistakeModalBody();
    });

    document.getElementById("btn-cancel-mistake-edit")?.addEventListener("click", () => {
      state.mistakeDraft = {
        editingId: null,
        category: "nikud",
        selectedText: "",
        context: "",
        location: buildCurrentMistakeLocation(),
      };
      state.mistakeModalTab = "queue";
      renderMistakeModalBody();
    });
  } else {
    document.getElementById("btn-mistake-start-report")?.addEventListener("click", () => {
      state.mistakeModalTab = "report";
      renderMistakeModalBody();
    });

    body.querySelectorAll("[data-mistake-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mistakeFilterCategory = btn.dataset.mistakeFilter;
        renderMistakeModalBody();
      });
    });

    document.getElementById("btn-copy-mistakes-prompt")?.addEventListener("click", () => {
      const items =
        state.mistakeFilterCategory === "all"
          ? getMistakes()
          : getMistakes().filter((m) => m.category === state.mistakeFilterCategory);
      const text = formatMistakesForPrompt(items);
      if (!navigator.clipboard?.writeText) {
        showToast(t().mistakeCopyErrorToast);
        return;
      }
      navigator.clipboard
        .writeText(text)
        .then(() => showToast(t().mistakeCopiedPromptToast(items.length)))
        .catch(() => showToast(t().mistakeCopyErrorToast));
    });

    document.getElementById("btn-copy-mistakes-json")?.addEventListener("click", () => {
      const items =
        state.mistakeFilterCategory === "all"
          ? getMistakes()
          : getMistakes().filter((m) => m.category === state.mistakeFilterCategory);
      const text = exportMistakesJson(items);
      if (!navigator.clipboard?.writeText) {
        showToast(t().mistakeCopyErrorToast);
        return;
      }
      navigator.clipboard
        .writeText(text)
        .then(() => showToast(t().mistakeCopiedJsonToast))
        .catch(() => showToast(t().mistakeCopyErrorToast));
    });

    document.getElementById("btn-export-mistakes-json")?.addEventListener("click", () => {
      const items = getMistakes();
      const blob = new Blob([exportMistakesJson(items)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `shem-mishmuel-mistakes-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(a.href);
    });

    document.getElementById("input-import-mistakes")?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        const res = importMistakesJson(await file.text(), { merge: true });
        syncMistakeCountBadge();
        if (state.currentMaamar) renderSeferSheet();
        renderMistakeModalBody();
        showToast(t().mistakeImportedToast(res.imported));
      } catch {
        showToast("Invalid JSON");
      }
    });

    document.getElementById("btn-clear-mistakes")?.addEventListener("click", () => {
      state.mistakeConfirmClear = true;
      renderMistakeModalBody();
    });

    document.getElementById("btn-cancel-clear-mistakes")?.addEventListener("click", () => {
      state.mistakeConfirmClear = false;
      renderMistakeModalBody();
    });

    document.getElementById("btn-confirm-clear-mistakes")?.addEventListener("click", () => {
      clearMistakes();
      state.mistakeConfirmClear = false;
      syncMistakeCountBadge();
      if (state.currentMaamar) renderSeferSheet();
      renderMistakeModalBody();
      showToast(t().mistakeClearedToast);
    });

    body.querySelectorAll("[data-edit-mistake]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = getMistakes().find((m) => m.id === btn.dataset.editMistake);
        if (!item) return;
        state.mistakeDraft = {
          editingId: item.id,
          category: item.category,
          selectedText: item.selectedText || "",
          context: item.context || "",
          location: item.location || buildCurrentMistakeLocation(),
        };
        state.mistakeModalTab = "report";
        renderMistakeModalBody();
      });
    });

    body.querySelectorAll("[data-delete-mistake]").forEach((btn) => {
      btn.addEventListener("click", () => {
        removeMistake(btn.dataset.deleteMistake);
        syncMistakeCountBadge();
        if (state.currentMaamar) renderSeferSheet();
        renderMistakeModalBody();
        showToast(t().mistakeDeletedToast);
      });
    });
  }
}

function openMistakeModal({ tab, category, selectedText, context, location, editingId } = {}) {
  document.getElementById("selection-toolbar")?.classList.add("hidden");
  document.getElementById("preview-popover")?.classList.add("hidden");
  hideRtPopover();

  const drawerDefaults = !location ? inferOpenDrawerMistakeDefaults() : null;
  const hasExplicitContext = Boolean(editingId || category || selectedText || context || location || drawerDefaults);
  state.mistakeModalTab = tab || (hasExplicitContext ? "report" : getMistakeCount() > 0 ? "queue" : "report");
  state.mistakeConfirmClear = false;

  const existing = editingId ? getMistakes().find((m) => m.id === editingId) : null;
  state.mistakeDraft = existing
    ? {
        editingId: existing.id,
        category: existing.category,
        selectedText: existing.selectedText || "",
        context: existing.context || "",
        location: existing.location || buildCurrentMistakeLocation(),
      }
    : {
        editingId: null,
        category: category || drawerDefaults?.category || "nikud",
        selectedText: selectedText !== undefined ? selectedText : drawerDefaults?.selectedText || "",
        context: context || "",
        location: buildCurrentMistakeLocation(location || drawerDefaults?.location || {}),
      };

  openModalShell("mistakes", t().mistakesModalTitle);
  renderMistakeModalBody();
}

function renderDisplayPrefsPopover() {
  const pop = document.getElementById("display-prefs-popover");
  if (!pop) return;
  const dict = t();
  const dirAttr = uiDirAttr();
  const curTheme = document.documentElement.getAttribute("data-theme") || "light";

  pop.innerHTML = `
    <div ${dirAttr}>
      <div class="prefs-group-label">${esc(dict.prefsThemeLabel)}</div>
      <div class="prefs-segmented">
        <button type="button" class="prefs-opt-btn${curTheme === "light" ? " active" : ""}" aria-pressed="${curTheme === "light"}" data-pref-theme="light">${esc(dict.prefsThemeLight)}</button>
        <button type="button" class="prefs-opt-btn${curTheme === "sepia" ? " active" : ""}" aria-pressed="${curTheme === "sepia"}" data-pref-theme="sepia">${esc(dict.prefsThemeSepia)}</button>
        <button type="button" class="prefs-opt-btn${curTheme === "dark" ? " active" : ""}" aria-pressed="${curTheme === "dark"}" data-pref-theme="dark">${esc(dict.prefsThemeDark)}</button>
      </div>
    </div>
    <div ${dirAttr}>
      <div class="prefs-group-label">${esc(dict.prefsFontLabel)}</div>
      <div class="prefs-segmented">
        <button type="button" class="prefs-opt-btn${state.fontFamily === "sbl" ? " active" : ""}" aria-pressed="${state.fontFamily === "sbl"}" data-pref-font="sbl">SBL Hebrew</button>
        <button type="button" class="prefs-opt-btn${state.fontFamily === "david" ? " active" : ""}" aria-pressed="${state.fontFamily === "david"}" data-pref-font="david">David Libre</button>
        <button type="button" class="prefs-opt-btn${state.fontFamily === "frank" ? " active" : ""}" aria-pressed="${state.fontFamily === "frank"}" data-pref-font="frank">Frank Ruhl</button>
      </div>
    </div>
    <div ${dirAttr}>
      <div class="prefs-group-label">${esc(dict.prefsDensityLabel)}</div>
      <div class="prefs-segmented">
        <button type="button" class="prefs-opt-btn${state.density === "compact" ? " active" : ""}" aria-pressed="${state.density === "compact"}" data-pref-density="compact">${esc(dict.prefsDensityCompact)}</button>
        <button type="button" class="prefs-opt-btn${state.density === "standard" ? " active" : ""}" aria-pressed="${state.density === "standard"}" data-pref-density="standard">${esc(dict.prefsDensityStandard)}</button>
        <button type="button" class="prefs-opt-btn${state.density === "spacious" ? " active" : ""}" aria-pressed="${state.density === "spacious"}" data-pref-density="spacious">${esc(dict.prefsDensitySpacious)}</button>
      </div>
    </div>
    <label class="prefs-toggle-row" ${dirAttr}>
      <span>${esc(dict.prefsInlineRt)}</span>
      <input type="checkbox" id="pref-inline-rt" ${state.inlineRt ? "checked" : ""} />
    </label>
    <label class="prefs-toggle-row" ${dirAttr}>
      <span>${esc(dict.prefsInlineTypos)}</span>
      <input type="checkbox" id="pref-inline-typos" ${state.inlineTypos ? "checked" : ""} />
    </label>
    <label class="prefs-toggle-row" ${dirAttr}>
      <span>${esc(dict.prefsQuietMarkup)}</span>
      <input type="checkbox" id="pref-quiet-markup" ${state.quietMarkup ? "checked" : ""} />
    </label>
  `;

  pop.querySelectorAll("[data-pref-theme]").forEach((b) =>
    b.addEventListener("click", () => {
      const nextTheme = b.dataset.prefTheme;
      applyTheme(nextTheme, true);
      pop.querySelectorAll("[data-pref-theme]").forEach((el) => {
        const isAct = el.dataset.prefTheme === nextTheme;
        el.classList.toggle("active", isAct);
        el.setAttribute("aria-pressed", String(isAct));
      });
    })
  );
  pop.querySelectorAll("[data-pref-font]").forEach((b) =>
    b.addEventListener("click", () => {
      state.fontFamily = b.dataset.prefFont;
      try { localStorage.setItem("sm_font_family", state.fontFamily); } catch {}
      applyDisplayPrefs();
      pop.querySelectorAll("[data-pref-font]").forEach((el) => {
        const isAct = el.dataset.prefFont === state.fontFamily;
        el.classList.toggle("active", isAct);
        el.setAttribute("aria-pressed", String(isAct));
      });
    })
  );
  pop.querySelectorAll("[data-pref-density]").forEach((b) =>
    b.addEventListener("click", () => {
      state.density = b.dataset.prefDensity;
      try { localStorage.setItem("sm_density", state.density); } catch {}
      applyDisplayPrefs();
      pop.querySelectorAll("[data-pref-density]").forEach((el) => {
        const isAct = el.dataset.prefDensity === state.density;
        el.classList.toggle("active", isAct);
        el.setAttribute("aria-pressed", String(isAct));
      });
    })
  );
  document.getElementById("pref-inline-rt")?.addEventListener("change", (e) => {
    state.inlineRt = Boolean(e.target.checked);
    try { localStorage.setItem("sm_inline_rt", String(state.inlineRt)); } catch {}
    applyDisplayPrefs();
  });
  document.getElementById("pref-inline-typos")?.addEventListener("change", (e) => {
    state.inlineTypos = Boolean(e.target.checked);
    try { localStorage.setItem("sm_inline_typos", String(state.inlineTypos)); } catch {}
    applyDisplayPrefs();
  });
  document.getElementById("pref-quiet-markup")?.addEventListener("change", (e) => {
    state.quietMarkup = Boolean(e.target.checked);
    try { localStorage.setItem("sm_quiet_markup", String(state.quietMarkup)); } catch {}
    applyDisplayPrefs();
  });
}

function copyTextWithAttribution(rawText, segIndex) {
  const m = state.currentMaamar;
  const textOut = state.showNikud ? rawText : stripNikudStr(rawText);
  const segLabel = isEn() ? `Seg. ${segIndex}` : `אות ${intToGematria(segIndex)}`;
  const url = window.location.origin + buildMaamarUrl(m?.maamar_id || "", { seg: segIndex });
  const full = `${textOut.trim()}\n\n— שם משמואל, ${m?.title?.header_he || ""}, ${segLabel}\n${url}`;
  navigator.clipboard?.writeText(full).then(() => showToast(t().copiedToast)).catch(() => {});
}

function bindGlobalEvents() {
  const scheduleSearchUrlSync = () => {
    clearTimeout(searchNavTimer);
    searchNavTimer = setTimeout(() => {
      router.navigate(getCurrentStateRoute(), {
        replace: true,
        info: { source: "search-input", preserveFocus: true },
      });
    }, 150);
  };

  const flushSearchUrlSync = () => {
    clearTimeout(searchNavTimer);
    router.navigate(getCurrentStateRoute(), {
      replace: true,
      info: { source: "search-input", preserveFocus: true },
    });
  };

  document.querySelectorAll(".lang-btn").forEach((btn) => {
    btn.addEventListener("click", () => setUiLanguage(btn.dataset.lang));
  });

  const tocSearchEl = document.getElementById("toc-search");
  tocSearchEl.addEventListener("input", (e) => {
    state.tocQuery = e.target.value;
    renderToc();
    if (state.activeView === "reader") scheduleSearchUrlSync();
  });
  tocSearchEl.addEventListener("change", () => {
    if (state.activeView === "reader") flushSearchUrlSync();
  });

  const toggleNikud = () => {
    state.showNikud = !state.showNikud;
    try {
      localStorage.setItem("sm_show_nikud", String(state.showNikud));
    } catch {
      // ignore storage errors
    }
    const nikudBtn = document.getElementById("btn-toggle-nikud");
    if (nikudBtn) {
      nikudBtn.classList.toggle("active", state.showNikud);
      nikudBtn.setAttribute("aria-pressed", String(state.showNikud));
    }
    if (state.currentMaamar) renderSeferSheet();
  };

  const togglePunct = () => {
    state.showPunct = !state.showPunct;
    try {
      localStorage.setItem("sm_show_punct", String(state.showPunct));
    } catch {
      // ignore storage errors
    }
    const punctBtn = document.getElementById("btn-toggle-punct");
    if (punctBtn) {
      punctBtn.classList.toggle("active", state.showPunct);
      punctBtn.setAttribute("aria-pressed", String(state.showPunct));
    }
    if (state.currentMaamar) renderSeferSheet();
  };

  document.getElementById("btn-toggle-nikud").addEventListener("click", toggleNikud);
  document.getElementById("btn-toggle-punct").addEventListener("click", togglePunct);

  document.getElementById("btn-font-inc").addEventListener("click", () => {
    state.fontScale = Math.min(1.35, +(state.fontScale + 0.08).toFixed(2));
    document.documentElement.style.setProperty("--scale", state.fontScale);
    try {
      localStorage.setItem("sm_font_scale", String(state.fontScale));
    } catch {
      // ignore storage errors
    }
  });

  document.getElementById("btn-font-dec").addEventListener("click", () => {
    state.fontScale = Math.max(0.82, +(state.fontScale - 0.08).toFixed(2));
    document.documentElement.style.setProperty("--scale", state.fontScale);
    try {
      localStorage.setItem("sm_font_scale", String(state.fontScale));
    } catch {
      // ignore storage errors
    }
  });

  const toggleTheme = () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "light" ? "sepia" : cur === "sepia" ? "dark" : "light";
    applyTheme(next, true);
  };

  document.getElementById("btn-theme-toggle").addEventListener("click", toggleTheme);

  document.getElementById("btn-mobile-controls")?.addEventListener("click", () => {
    const panel = document.getElementById("toolbar-actions");
    if (panel?.classList.contains("mobile-open")) {
      closeMobileControls();
    } else {
      openMobileControls();
    }
  });

  document.getElementById("btn-mobile-toc").addEventListener("click", () => {
    const sidebar = document.getElementById("toc-sidebar");
    if (sidebar?.classList.contains("open")) {
      closeMobileToc();
    } else {
      openMobileToc();
    }
  });
  document.getElementById("btn-close-toc")?.addEventListener("click", () => closeMobileToc({ restoreFocus: true }));
  document.getElementById("toc-backdrop")?.addEventListener("click", () => closeMobileToc({ restoreFocus: true }));

  const tocTreeEl = document.getElementById("toc-tree");
  tocTreeEl?.addEventListener("click", (e) => {
    const collapseBtn = e.target.closest?.("[data-toc-collapse]");
    if (collapseBtn) {
      const key = collapseBtn.dataset.tocCollapse;
      const groupEl = collapseBtn.closest(".toc-year-group, .toc-section-block");
      const bodyEl = groupEl?.querySelector(":scope > .toc-year-body, :scope > .toc-section-body");
      if (key && groupEl && bodyEl) {
        const willCollapse = !groupEl.classList.contains("collapsed");
        if (willCollapse) state.collapsedTocGroups.add(key);
        else state.collapsedTocGroups.delete(key);
        groupEl.classList.toggle("collapsed", willCollapse);
        collapseBtn.setAttribute("aria-expanded", willCollapse ? "false" : "true");
        bodyEl.hidden = willCollapse;
        if (!willCollapse) syncTocStickyOffsets();
      }
      return;
    }
    if (
      e.defaultPrevented ||
      e.button !== 0 ||
      e.ctrlKey ||
      e.metaKey ||
      e.shiftKey ||
      e.altKey
    ) {
      return;
    }
    if (e.target.closest?.(".toc-maamar-btn") && window.innerWidth <= MOBILE_BREAKPOINT) {
      closeMobileToc();
    }
  });
  if (tocTreeEl && typeof ResizeObserver !== "undefined") {
    new ResizeObserver(() => syncTocStickyOffsets()).observe(tocTreeEl);
  }

  document.querySelectorAll(".axis-tab").forEach((tab) => {
    tab.addEventListener("click", (e) => {
      if (
        state.activeView !== "reader" &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.shiftKey &&
        !e.altKey &&
        e.button === 0
      ) {
        e.preventDefault();
        state.tocAxis = tab.dataset.axis;
        document.querySelectorAll(".axis-tab").forEach((b) => {
          const active = b.dataset.axis === state.tocAxis;
          b.classList.toggle("active", active);
          if (active) b.setAttribute("aria-current", "true");
          else b.removeAttribute("aria-current");
        });
        renderToc();
        syncStaticLinkHrefs();
      }
    });
  });

  document.getElementById("btn-print-maamar").addEventListener("click", openPrintModal);
  document.getElementById("btn-open-search")?.addEventListener("click", openSearchModal);
  document.getElementById("btn-open-study")?.addEventListener("click", openStudyHubModal);
  document.getElementById("btn-open-mistakes")?.addEventListener("click", () => {
    const sel = consumeActiveSelection();
    closeMobileControls();
    if (sel) {
      openMistakeModal({
        tab: "report",
        category: inferCategoryFromContainerType(sel.location.containerType),
        selectedText: sel.selectedText,
        location: sel.location,
      });
    } else {
      openMistakeModal();
    }
  });
  document.getElementById("btn-open-shortcuts")?.addEventListener("click", openShortcutsModal);
  document.getElementById("btn-focus-mode")?.addEventListener("click", toggleFocusMode);

  document.getElementById("btn-display-prefs")?.addEventListener("click", (e) => {
    e.stopPropagation();
    const pop = document.getElementById("display-prefs-popover");
    const btn = document.getElementById("btn-display-prefs");
    if (!pop) return;
    const isHidden = pop.classList.contains("hidden");
    if (isHidden) {
      renderDisplayPrefsPopover();
      pop.classList.remove("hidden");
      btn?.setAttribute("aria-expanded", "true");
    } else {
      pop.classList.add("hidden");
      btn?.setAttribute("aria-expanded", "false");
    }
  });
  document.getElementById("display-prefs-popover")?.addEventListener("click", (e) => {
    e.stopPropagation();
  });

  document.getElementById("btn-drawer-prev-cit")?.addEventListener("click", () => stepCitationInDrawer(-1));
  document.getElementById("btn-drawer-next-cit")?.addEventListener("click", () => stepCitationInDrawer(1));
  document.getElementById("btn-drawer-dock")?.addEventListener("click", () => {
    state.isDrawerDocked = !state.isDrawerDocked;
    try { localStorage.setItem("sm_drawer_docked", String(state.isDrawerDocked)); } catch {}
    syncDrawerDockLayout();
  });

  document.getElementById("maamar-mini-outline")?.addEventListener("click", (e) => {
    const segBtn = e.target.closest?.("[data-jump-seg]");
    if (segBtn) {
      const segNum = Number(segBtn.dataset.jumpSeg);
      document.getElementById(`seg-${segNum}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    const targetBtn = e.target.closest?.("[data-jump-target]");
    if (targetBtn) {
      document.querySelector(targetBtn.dataset.jumpTarget)?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (e.target.closest?.("#btn-toggle-learned") && state.currentMaamarId) {
      toggleMaamarLearned(state.currentMaamarId);
      renderMiniOutline();
      renderToc();
    }
  });

  const closeDrawerByNav = () => {
    router.navigate(
      getCurrentStateRoute({ footnote: null, anchor: null, audit: null, parallel: null, selfref: null }),
      { info: { preserveFocus: true } }
    );
  };

  document.getElementById("btn-close-drawer").addEventListener("click", closeDrawerByNav);
  document.getElementById("drawer-backdrop").addEventListener("click", closeDrawerByNav);

  const closeModalByNav = () => closeActiveModal();
  document.getElementById("btn-close-modal").addEventListener("click", closeModalByNav);
  document.getElementById("modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModalByNav();
  });
  document.getElementById("modal-body")?.addEventListener("click", (e) => {
    if (e.target.closest?.("[data-search-jump], [data-study-jump], [data-mistake-jump]")) {
      closeProvenanceModalDom();
    }
  });

  document.getElementById("drawer-body")?.addEventListener("click", (e) => {
    const reportBtn = e.target.closest?.("[data-report-drawer]");
    if (!reportBtn) return;
    const sel = consumeActiveSelection();
    const defaults = inferOpenDrawerMistakeDefaults();
    if (defaults) {
      openMistakeModal({
        tab: "report",
        category: defaults.category,
        selectedText: sel ? sel.selectedText : defaults.selectedText,
        location: sel
          ? {
              ...defaults.location,
              containerType: sel.location.containerType,
              charStart: sel.location.charStart,
              charEnd: sel.location.charEnd,
              occurrenceIndex: sel.location.occurrenceIndex,
              occurrenceTotal: sel.location.occurrenceTotal,
              prefix: sel.location.prefix,
              suffix: sel.location.suffix,
            }
          : defaults.location,
      });
    } else if (sel) {
      openMistakeModal({
        tab: "report",
        selectedText: sel.selectedText,
        location: sel.location,
      });
    } else {
      openMistakeModal({ tab: "report" });
    }
  });

  document.getElementById("rt-popover")?.addEventListener("click", (e) => {
    const reportBtn = e.target.closest?.("#btn-popover-report");
    if (!reportBtn) return;
    e.stopPropagation();
    const meta = state.activePopoverMeta;
    if (!meta) return;
    const category = meta.typoSugg ? "typo" : meta.rtText ? "rashei_tevos" : "gloss";
    const selectedText = meta.glossPhrase || meta.anchorText || "";
    const targetSnippet = meta.typoSugg || meta.rtText || meta.glossText || null;
    const targetType = meta.typoSugg ? "typo" : meta.rtText ? "rashei_tevos" : "gloss";
    const targetId = meta.typoId || meta.rtId || meta.glossId || null;
    openMistakeModal({
      tab: "report",
      category,
      selectedText,
      location: {
        segIndex: meta.segIndex || state.currentSegIndex || null,
        targetType,
        targetId,
        targetSnippet,
        urlPath: state.currentMaamar
          ? buildMaamarUrl(state.currentMaamar.maamar_id, { seg: meta.segIndex || state.currentSegIndex || null })
          : window.location.pathname + window.location.search,
      },
    });
  });

  // Mobile Bottom Sheet Swipe-to-Dismiss via TinyGesture
  attachBottomSheetSwipe(document.getElementById("source-drawer"), {
    scrollEl: document.getElementById("drawer-body"),
    backdropEl: document.getElementById("drawer-backdrop"),
    handleSelector: ".drawer-header",
    onDismiss: closeDrawerByNav,
  });
  attachBottomSheetSwipe(document.getElementById("modal-card"), {
    scrollEl: document.getElementById("modal-body"),
    backdropEl: document.getElementById("modal-backdrop"),
    handleSelector: ".modal-header",
    onDismiss: closeModalByNav,
  });

  const topicSearchEl = document.getElementById("topic-search");
  topicSearchEl.addEventListener("input", (e) => {
    state.topicQuery = e.target.value;
    renderTopicsView();
    if (state.activeView === "topics") scheduleSearchUrlSync();
  });
  topicSearchEl.addEventListener("change", () => {
    if (state.activeView === "topics") flushSearchUrlSync();
  });

  const sourceSearchEl = document.getElementById("source-search");
  sourceSearchEl.addEventListener("input", (e) => {
    state.sourceQuery = e.target.value;
    renderSourcesView();
    if (state.activeView === "sources") scheduleSearchUrlSync();
  });
  sourceSearchEl.addEventListener("change", () => {
    if (state.activeView === "sources") flushSearchUrlSync();
  });

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openSearchModal();
      return;
    }
    if (e.target.matches("input, textarea, select")) {
      if (e.key === "Escape") {
        hideRtPopover();
        document.getElementById("display-prefs-popover")?.classList.add("hidden");
        document.getElementById("btn-display-prefs")?.setAttribute("aria-expanded", "false");
        document.getElementById("preview-popover")?.classList.add("hidden");
        document.getElementById("selection-toolbar")?.classList.add("hidden");
        closeMobileToc({ restoreFocus: true });
        closeMobileControls({ restoreFocus: true });
        if (state.activeModalType) closeActiveModal();
      }
      return;
    }
    if (e.key === "/") {
      e.preventDefault();
      if (window.innerWidth <= MOBILE_BREAKPOINT) {
        openMobileToc({ focusTarget: "search" });
      } else {
        document.getElementById("toc-search")?.focus();
      }
    } else if (e.key === "?" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      openShortcutsModal();
    } else if (e.key.toLowerCase() === "f" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      toggleFocusMode();
    } else if (e.key.toLowerCase() === "n" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      toggleNikud();
    } else if (e.key.toLowerCase() === "p" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      togglePunct();
    } else if (e.key.toLowerCase() === "t" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      toggleTheme();
    } else if (e.key.toLowerCase() === "l" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      setUiLanguage(state.uiLang === "he" ? "en" : "he");
    } else if (e.key.toLowerCase() === "r" && !e.ctrlKey && !e.metaKey && !e.altKey && !state.activeModalType) {
      e.preventDefault();
      const sel = consumeActiveSelection();
      if (sel) {
        openMistakeModal({
          tab: "report",
          category: inferCategoryFromContainerType(sel.location.containerType),
          selectedText: sel.selectedText,
          location: sel.location,
        });
      } else {
        openMistakeModal({ tab: "report" });
      }
    } else if (e.key === "[" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      stepCitationInDrawer(-1);
    } else if (e.key === "]" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      stepCitationInDrawer(1);
    } else if ((e.key.toLowerCase() === "j" || e.key.toLowerCase() === "k") && !e.ctrlKey && !e.metaKey && !e.altKey && state.activeView === "reader" && state.currentMaamar) {
      const segs = (state.currentMaamar.segments || []).filter((s) => !(s.discourse_role === "year_header" && s.source_raw.length < 40));
      if (!segs.length) return;
      const curIdx = segs.findIndex((s) => s.seg_index === state.currentSegIndex);
      const delta = e.key.toLowerCase() === "j" ? 1 : -1;
      const nextIdx = curIdx < 0 ? 0 : Math.max(0, Math.min(segs.length - 1, curIdx + delta));
      const targetSeg = segs[nextIdx];
      if (targetSeg) {
        document.getElementById(`seg-${targetSeg.seg_index}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } else if (e.shiftKey && (e.key === "ArrowLeft" || e.key === "ArrowRight") && state.activeView === "reader" && state.currentMaamarId) {
      const idx = state.flatTocList.findIndex((x) => x.maamar_id === state.currentMaamarId);
      if (idx >= 0) {
        const delta = e.key === "ArrowLeft" ? 1 : -1;
        const target = state.flatTocList[idx + delta];
        if (target) {
          e.preventDefault();
          router.navigate(buildMaamarUrl(target.maamar_id));
        }
      }
    } else if (e.key.toLowerCase() === "v" && !e.ctrlKey && !e.metaKey && !e.altKey && state.studyMode === "kinyan" && state.currentMaamar) {
      const nextSeg = (state.currentMaamar.segments || []).find(
        (s) =>
          !(s.discourse_role === "year_header" && s.source_raw.length < 40) &&
          !state.kinyanRevealed.has(`seg-${s.seg_index}`)
      );
      if (nextSeg) {
        const nextRevealed = new Set(state.kinyanRevealed);
        nextRevealed.add(`seg-${nextSeg.seg_index}`);
        router.navigate(getCurrentStateRoute({ revealed: serializeRevealedSet(nextRevealed) }), { info: { source: "reveal", preserveFocus: true } });
      }
    } else if (e.key === "Escape") {
      hideRtPopover();
      document.getElementById("display-prefs-popover")?.classList.add("hidden");
      document.getElementById("btn-display-prefs")?.setAttribute("aria-expanded", "false");
      document.getElementById("preview-popover")?.classList.add("hidden");
      document.getElementById("selection-toolbar")?.classList.add("hidden");
      closeMobileToc({ restoreFocus: true });
      closeMobileControls({ restoreFocus: true });
      if (state.isProvenanceModalOpen || state.activeModalType) {
        closeModalByNav();
      } else if (state.activeDrawerCit || state.activeDrawerAuditId || state.activeDrawerParallelId || state.activeDrawerSelfRefId) {
        closeDrawerByNav();
      }
    }
  });

  const sheetEl = document.getElementById("sefer-sheet");
  if (sheetEl) {
    let previewTimer = null;
    const previewPop = document.getElementById("preview-popover");
    const hidePreview = () => {
      clearTimeout(previewTimer);
      previewPop?.classList.add("hidden");
    };

    sheetEl.addEventListener("pointerover", (e) => {
      if (e.pointerType !== "mouse" && e.pointerType !== "pen") return;
      const trigger = e.target.closest?.(".rt-abbr, .term-gloss, .text-typo");
      if (trigger && !trigger.closest(".self-ref-link")) {
        hidePreview();
        if (!activePopoverPinned) {
          showInlinePopover(trigger, { pin: false, point: { x: e.clientX, y: e.clientY } });
        }
        return;
      }
      const citTarget = e.target.closest?.(".cit-phrase[data-cit-id], .cit-sup[data-cit-id], .heara-item[data-cit-id]");
      if (citTarget && state.currentMaamar && previewPop) {
        clearTimeout(previewTimer);
        previewTimer = setTimeout(() => {
          const cid = citTarget.dataset.citId;
          const aIdx = Number(citTarget.dataset.anchorIdx || 0);
          const cit = (state.currentMaamar.citations || []).find((c) => c.citation_id === cid);
          if (!cit) return;
          const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);
          const activeExtra = aIdx > 0 ? cit.extra_anchors?.[aIdx - 1] : null;
          const rawEx =
            (aIdx > 0 && activeExtra?.excerpt_he) ||
            cit.canonical_excerpt_he ||
            "";
          const activeQuoteSpans = aIdx > 0 ? activeExtra?.quote_spans : cit.quote_spans;
          const activeDiyukSpan = !(aIdx > 0 && activeExtra?.excerpt_he)
            ? cit.diyuk_check?.diyuk_span
            : null;
          const bodyHtml = isSourceTextUnavailable(cit)
            ? esc(t().hearaUnavailableHint)
            : buildCenteredExcerptPreview(
                rawEx,
                { quoteSpans: activeQuoteSpans, diyukSpan: activeDiyukSpan },
                esc,
                200
              );
          previewPop.innerHTML = `<div class="preview-popover-title" ${uiDirAttr()}>${esc(refUi)}</div><div class="preview-popover-body" dir="rtl">${bodyHtml}</div>`;
          const r = citTarget.getBoundingClientRect();
          previewPop.style.left = `${Math.max(12, Math.min(window.innerWidth - 372, r.left))}px`;
          previewPop.style.top = `${Math.max(66, r.top - 105)}px`;
          previewPop.classList.remove("hidden");
        }, 200);
      }
      const srTarget = e.target.closest?.(".self-ref-link[data-selfref-id]");
      if (srTarget && state.currentMaamar && previewPop) {
        clearTimeout(previewTimer);
        previewTimer = setTimeout(() => {
          const srid = srTarget.dataset.selfrefId;
          const sr = (state.currentMaamar.self_refs || []).find((s) => s.self_ref_id === srid);
          if (!sr) return;
          const targetMid = sr.target_maamar_id && state.tocById[sr.target_maamar_id] ? sr.target_maamar_id : null;
          const targetToc = targetMid ? state.tocById[targetMid] : null;
          const cachedTarget = targetMid ? state.maamarCache[targetMid] : null;
          const popTitle = targetToc ? targetToc.header_he : sr.display_ref_he;
          const rawEx =
            cachedTarget?.mavo?.summary_he ||
            targetToc?.one_line_summary_he ||
            sr.target_excerpt_he ||
            "";
          const snippet = rawEx.length > 260 ? `${rawEx.slice(0, 260)}…` : rawEx;
          previewPop.innerHTML = `<div class="preview-popover-title" ${uiDirAttr()}>${esc(popTitle)}</div><div class="preview-popover-body" dir="rtl">${esc(snippet)}</div>`;
          const r = srTarget.getBoundingClientRect();
          previewPop.style.left = `${Math.max(12, Math.min(window.innerWidth - 372, r.left))}px`;
          previewPop.style.top = `${Math.max(66, r.top - 105)}px`;
          previewPop.classList.remove("hidden");
        }, 200);
      }
      const chip = e.target.closest?.(".seg-gloss-chip[data-gloss-id]");
      if (chip) {
        const chipId = chip.dataset.glossId;
        sheetEl.querySelectorAll(`[data-gloss-id="${cssEscapeId(chipId)}"]`).forEach((node) => {
          node.classList.add("gloss-hover");
        });
      }
    });

    sheetEl.addEventListener("pointerout", (e) => {
      if (e.pointerType !== "mouse" && e.pointerType !== "pen") return;
      if (e.target.closest?.(".cit-phrase[data-cit-id], .cit-sup[data-cit-id], .heara-item[data-cit-id], .self-ref-link[data-selfref-id]")) {
        hidePreview();
      }
      const fromTrigger = e.target.closest?.(".rt-abbr, .term-gloss, .text-typo");
      if (fromTrigger && !fromTrigger.closest(".self-ref-link")) {
        if (!activePopoverPinned) {
          const rawToTrigger = e.relatedTarget?.closest?.(".rt-abbr, .term-gloss, .text-typo");
          const toTrigger = rawToTrigger && !rawToTrigger.closest(".self-ref-link") ? rawToTrigger : null;
          if (!toTrigger) {
            hideRtPopover();
          }
        }
        return;
      }
      const fromChip = e.target.closest?.(".seg-gloss-chip[data-gloss-id]");
      if (fromChip) {
        const toChip = e.relatedTarget?.closest?.(".seg-gloss-chip[data-gloss-id]");
        if (toChip !== fromChip) {
          const chipId = fromChip.dataset.glossId;
          sheetEl.querySelectorAll(`[data-gloss-id="${cssEscapeId(chipId)}"]`).forEach((node) => {
            node.classList.remove("gloss-hover");
          });
        }
      }
    });

    sheetEl.addEventListener("focusin", (e) => {
      if (activePopoverPinned) return;
      const trigger = e.target.closest?.(".rt-abbr, .term-gloss, .text-typo");
      if (trigger && !trigger.closest(".self-ref-link") && trigger.matches(":focus-visible")) {
        showInlinePopover(trigger, { pin: false });
      }
    });

    sheetEl.addEventListener("focusout", (e) => {
      if (activePopoverPinned) return;
      const fromTrigger = e.target.closest?.(".rt-abbr, .term-gloss, .text-typo");
      if (!fromTrigger || fromTrigger.closest(".self-ref-link")) return;
      const rawToTrigger = e.relatedTarget?.closest?.(".rt-abbr, .term-gloss, .text-typo");
      const toTrigger = rawToTrigger && !rawToTrigger.closest(".self-ref-link") ? rawToTrigger : null;
      if (!toTrigger) {
        hideRtPopover();
      }
    });

    sheetEl.addEventListener("click", (e) => {
      const bmBtn = e.target.closest?.("[data-bookmark-seg]");
      if (bmBtn && state.currentMaamar) {
        const sIdx = Number(bmBtn.dataset.bookmarkSeg);
        const seg = (state.currentMaamar.segments || []).find((s) => s.seg_index === sIdx);
        const added = toggleSegmentBookmark({
          maamarId: state.currentMaamar.maamar_id,
          segIndex: sIdx,
          titleHe: state.currentMaamar.title?.header_he || "",
          snippetHe: stripNikudStr(seg?.source_raw || ""),
        });
        renderSeferSheet();
        renderToc();
        showToast(added ? t().bookmarkAddedToast : t().bookmarkRemovedToast);
        return;
      }

      const toggleNoteBtn = e.target.closest?.("[data-toggle-note-seg]");
      if (toggleNoteBtn && state.currentMaamar) {
        const sIdx = Number(toggleNoteBtn.dataset.toggleNoteSeg);
        const key = `${state.currentMaamar.maamar_id}:${sIdx}`;
        if (state.openNoteSegs.has(key)) state.openNoteSegs.delete(key);
        else state.openNoteSegs.add(key);
        renderSeferSheet();
        document.querySelector(`[data-note-input-seg="${sIdx}"]`)?.focus();
        return;
      }

      const saveNoteBtn = e.target.closest?.("[data-save-note-seg]");
      if (saveNoteBtn && state.currentMaamar) {
        const sIdx = Number(saveNoteBtn.dataset.saveNoteSeg);
        const ta = sheetEl.querySelector(`[data-note-input-seg="${sIdx}"]`);
        saveSegmentNote(state.currentMaamar.maamar_id, sIdx, ta?.value || "", state.currentMaamar.title?.header_he || "");
        state.openNoteSegs.delete(`${state.currentMaamar.maamar_id}:${sIdx}`);
        renderSeferSheet();
        showToast(t().noteSavedToast);
        return;
      }

      const delNoteBtn = e.target.closest?.("[data-delete-note-seg]");
      if (delNoteBtn && state.currentMaamar) {
        const sIdx = Number(delNoteBtn.dataset.deleteNoteSeg);
        saveSegmentNote(state.currentMaamar.maamar_id, sIdx, "", "");
        state.openNoteSegs.delete(`${state.currentMaamar.maamar_id}:${sIdx}`);
        renderSeferSheet();
        return;
      }

      const cancelNoteBtn = e.target.closest?.("[data-cancel-note-seg]");
      if (cancelNoteBtn && state.currentMaamar) {
        const sIdx = Number(cancelNoteBtn.dataset.cancelNoteSeg);
        state.openNoteSegs.delete(`${state.currentMaamar.maamar_id}:${sIdx}`);
        renderSeferSheet();
        return;
      }

      const copySegBtn = e.target.closest?.("[data-copy-seg]");
      if (copySegBtn && state.currentMaamar) {
        const sIdx = Number(copySegBtn.dataset.copySeg);
        const seg = (state.currentMaamar.segments || []).find((s) => s.seg_index === sIdx);
        if (seg) copyTextWithAttribution(seg.source_nikud || seg.source_raw || "", sIdx);
        return;
      }

      const reportSegBtn = e.target.closest?.("[data-report-seg]");
      if (reportSegBtn && state.currentMaamar) {
        const sIdx = Number(reportSegBtn.dataset.reportSeg);
        const sel = consumeActiveSelection();
        const useSel = sel && (!sel.location.segIndex || sel.location.segIndex === sIdx);
        openMistakeModal({
          tab: "report",
          category: useSel ? inferCategoryFromContainerType(sel.location.containerType) : undefined,
          selectedText: useSel ? sel.selectedText : "",
          location: {
            ...(useSel ? sel.location : {}),
            view: "reader",
            maamarId: state.currentMaamar.maamar_id,
            maamarHeaderHe: state.currentMaamar.title?.header_he || "",
            segIndex: sIdx,
            urlPath: buildMaamarUrl(state.currentMaamar.maamar_id, {
              seg: sIdx,
              sub: useSel ? sel.location.subIndex : null,
            }),
            targetType: useSel ? "selection" : "segment",
          },
        });
        return;
      }

      const reportParBtn = e.target.closest?.("[data-report-parallel]");
      if (reportParBtn && state.currentMaamar) {
        const pid = reportParBtn.dataset.reportParallel;
        const par = (state.currentMaamar.parallels || []).find((p) => p.parallel_id === pid);
        if (par) {
          openMistakeModal({
            tab: "report",
            category: "parallel",
            selectedText: (par.target_excerpt_he || "").slice(0, 140).trim(),
            location: {
              view: "reader",
              maamarId: state.currentMaamar.maamar_id,
              maamarHeaderHe: state.currentMaamar.title?.header_he || "",
              segIndex: Number(par.seg_index) || state.currentSegIndex || null,
              urlPath: buildMaamarUrl(state.currentMaamar.maamar_id, { parallel: par.parallel_id }),
              targetType: "parallel",
              targetId: par.parallel_id,
              targetRef: formatRefUi(par.sefaria_ref, par.display_ref_he) || null,
            },
          });
        }
        return;
      }

      const delHlBtn = e.target.closest?.("[data-del-highlight-seg]");
      if (delHlBtn && state.currentMaamar) {
        const sIdx = Number(delHlBtn.dataset.delHighlightSeg);
        removeSegmentHighlight(state.currentMaamar.maamar_id, sIdx, delHlBtn.dataset.highlightText || "");
        renderSeferSheet();
        return;
      }

      const kinyanActBtn = e.target.closest?.("[data-kinyan-action]");
      if (kinyanActBtn && state.currentMaamar) {
        const act = kinyanActBtn.dataset.kinyanAction;
        const nextRevealed = new Set();
        if (act === "reveal-all") {
          nextRevealed.add("mavo");
          for (const s of state.currentMaamar.segments || []) nextRevealed.add(`seg-${s.seg_index}`);
        }
        router.navigate(getCurrentStateRoute({ revealed: serializeRevealedSet(nextRevealed) }), {
          info: { source: "reveal", preserveFocus: true },
        });
        return;
      }

      const trailLink = e.target.closest?.("[data-return-trail]");
      if (trailLink) {
        e.preventDefault();
        const item = state.returnTrail.pop();
        if (item) {
          router.navigate(buildMaamarUrl(item.maamarId, { seg: item.seg, sub: item.sub }), { info: { source: "return-trail" } });
        }
        return;
      }

      if (e.target.closest?.("[data-clear-trail]")) {
        state.returnTrail = [];
        renderSeferSheet();
        return;
      }

      const trigger = e.target.closest?.(".rt-abbr, .term-gloss, .text-typo");
      if (trigger && !trigger.closest(".self-ref-link")) {
        if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) {
          return;
        }
        e.preventDefault();
        e.stopPropagation();
        hidePreview();
        showInlinePopover(trigger, { pin: true, point: { x: e.clientX, y: e.clientY } });
        return;
      }
      const chip = e.target.closest?.(".seg-gloss-chip[data-gloss-id]");
      if (chip) {
        const chipId = chip.dataset.glossId;
        const inlineEl = sheetEl.querySelector(`.term-gloss[data-gloss-id="${cssEscapeId(chipId)}"]`);
        if (!inlineEl) return;
        const rect = getAnchorRect(inlineEl);
        const topSafe = (document.querySelector(".top-bar")?.getBoundingClientRect().bottom || 0) + 6;
        const isVisible = rect.bottom > topSafe && rect.top < window.innerHeight - 12;
        if (isVisible) {
          e.stopPropagation();
          hidePreview();
          showInlinePopover(inlineEl, {
            pin: true,
            point: { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 },
          });
        } else {
          hideRtPopover();
          inlineEl.scrollIntoView({ behavior: "smooth", block: "center" });
          pulseGlossGroup(chipId);
        }
      }
    });

    sheetEl.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const trigger = e.target.closest?.(".rt-abbr, .term-gloss, .text-typo");
      if (trigger && !trigger.closest(".self-ref-link")) {
        e.preventDefault();
        e.stopPropagation();
        showInlinePopover(trigger, { pin: true });
        return;
      }
      const chip = e.target.closest?.(".seg-gloss-chip[data-gloss-id]");
      if (chip) {
        e.preventDefault();
        e.stopPropagation();
        chip.click();
      }
    });
  }

  document.addEventListener(
    "pointerdown",
    (e) => {
      if (
        e.target.closest?.(
          "#btn-open-mistakes, [data-report-seg], [data-report-drawer], [data-report-parallel], #sel-report-mistake"
        )
      ) {
        const cap = captureDomSelection();
        if (cap) {
          pendingSelectionCapture = { ts: Date.now(), data: cap };
        }
      }
    },
    true
  );

  const selToolbar = document.getElementById("selection-toolbar");
  document.addEventListener("mouseup", () => {
    setTimeout(() => {
      if (!selToolbar || state.activeView !== "reader" || !state.currentMaamar) return;
      const sel = window.getSelection();
      const text = sel?.toString().trim() || "";
      const anchorNode = sel?.anchorNode;
      const segBlock = (anchorNode?.nodeType === 3 ? anchorNode.parentElement : anchorNode)?.closest?.(".segment-block[data-seg]");
      if (!text || text.length < 2 || !segBlock) {
        selToolbar.classList.add("hidden");
        return;
      }
      const selCap = captureDomSelection();
      const sIdx = Number(segBlock.dataset.seg);
      const rect = sel.getRangeAt(0).getBoundingClientRect();
      const dict = t();
      selToolbar.innerHTML = `
        <button type="button" class="selection-toolbar-btn" id="sel-copy-cit">${esc(dict.copyWithCitBtn)}</button>
        <button type="button" class="selection-toolbar-btn" id="sel-add-hl">${esc(dict.highlightBtn)}</button>
        <button type="button" class="selection-toolbar-btn" id="sel-report-mistake">${esc(dict.reportMistakeSelBtn)}</button>
      `;
      selToolbar.classList.remove("hidden");
      const tbWidth = selToolbar.offsetWidth || 260;
      selToolbar.style.left = `${Math.max(12, Math.min(window.innerWidth - tbWidth - 12, rect.left + rect.width / 2 - tbWidth / 2))}px`;
      selToolbar.style.top = `${Math.max(66, rect.top - 42)}px`;

      document.getElementById("sel-copy-cit")?.addEventListener("click", () => {
        copyTextWithAttribution(text, sIdx);
        selToolbar.classList.add("hidden");
      });
      document.getElementById("sel-add-hl")?.addEventListener("click", () => {
        addSegmentHighlight(state.currentMaamar.maamar_id, sIdx, text);
        selToolbar.classList.add("hidden");
        renderSeferSheet();
        showToast(dict.highlightAddedToast);
      });
      document.getElementById("sel-report-mistake")?.addEventListener("click", () => {
        pendingSelectionCapture = null;
        selToolbar.classList.add("hidden");
        openMistakeModal({
          tab: "report",
          category: selCap ? inferCategoryFromContainerType(selCap.location.containerType) : "nikud",
          selectedText: selCap?.selectedText || text,
          location: selCap?.location || {
            view: "reader",
            maamarId: state.currentMaamar.maamar_id,
            maamarHeaderHe: state.currentMaamar.title?.header_he || "",
            segIndex: sIdx,
            urlPath: buildMaamarUrl(state.currentMaamar.maamar_id, { seg: sIdx }),
            targetType: "selection",
          },
        });
      });
    }, 10);
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest?.("#display-prefs-popover, #btn-display-prefs")) {
      document.getElementById("display-prefs-popover")?.classList.add("hidden");
      document.getElementById("btn-display-prefs")?.setAttribute("aria-expanded", "false");
    }
    if (!e.target.closest?.(".rt-abbr, .term-gloss, .text-typo, .seg-gloss-chip, #rt-popover")) {
      hideRtPopover();
    }
    const panel = document.getElementById("toolbar-actions");
    if (
      panel?.classList.contains("mobile-open") &&
      !e.target.closest?.("#toolbar-actions") &&
      !e.target.closest?.("#btn-mobile-controls")
    ) {
      closeMobileControls();
    }
  });

  window.addEventListener(
    "scroll",
    () => {
      if (activePopoverScrollY === null || Math.abs(window.scrollY - activePopoverScrollY) > 4) {
        hideRtPopover();
      }
      document.getElementById("preview-popover")?.classList.add("hidden");
      updateReadingProgress();
      if (
        state.activeView !== "reader" ||
        !state.currentMaamar ||
        routeTransitionDepth > 0 ||
        performance.now() < suppressScrollSpyUntil
      ) {
        return;
      }
      clearTimeout(scrollSpyTimer);
      scrollSpyTimer = setTimeout(() => {
        if (
          state.activeView !== "reader" ||
          !state.currentMaamar ||
          routeTransitionDepth > 0 ||
          performance.now() < suppressScrollSpyUntil
        ) {
          return;
        }
        const { seg, sub } = detectVisibleReaderPosition();
        if (seg !== state.currentSegIndex || sub !== state.currentSubSegIndex) {
          router.navigate(getCurrentStateRoute({ seg, sub }), {
            replace: true,
            info: { source: "scroll-sync", preserveFocus: true },
          });
        }
      }, 180);
    },
    { passive: true }
  );
  window.addEventListener(
    "resize",
    () => {
      hideRtPopover();
      syncTopBarHeight();
      syncDrawerDockLayout();
      if (window.innerWidth > MOBILE_BREAKPOINT) {
        closeMobileToc();
        closeMobileControls();
      } else {
        syncMobileTocA11y();
        syncBodyScrollLock();
      }
    },
    { passive: true }
  );
}

init();
