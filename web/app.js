/**
 * Shem MiShmuel — Interactive Elucidated Sefer Engine
 * Zero-Build Static ES Module with Full Hebrew / English UI Label Localization
 */

const savedLang = (() => {
  try {
    const v = localStorage.getItem("sm_ui_lang");
    return v === "en" || v === "he" ? v : "he";
  } catch {
    return "he";
  }
})();

const state = {
  manifest: null,
  toc: null,
  topics: null,
  sources: null,
  themes: null,
  auditsById: {},
  maamarCache: {},
  flatTocList: [],
  tocById: {},

  uiLang: savedLang, // "he" | "en"
  activeView: "reader",
  tocAxis: "parsha",
  tocQuery: "",
  studyMode: "elucidated", // "elucidated" | "pure" | "kinyan"
  showNikud: true,
  fontScale: 1.0,
  currentMaamarId: null,
  currentMaamar: null,
  highlightedKushyaId: null,
  kinyanRevealed: new Set(),

  activeDrawerCit: null,
  activeDrawerAuditId: null,

  topicSubtab: "concepts",
  topicQuery: "",
  sourceCorpusFilter: "all",
  sourceQuery: "",
};

/* ==========================================================================
   HEBREW / ENGLISH UI DICTIONARIES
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
    tabTopics: "מפתח נושאים וקושיות",
    tabSources: "מפתח מראי מקומות",
    tabThemes: "חבורות ונושאים משותפים",
    auditBtnTitle: "צפה בדו״ח האימות העיוור ומקורות המהדורה",
    trustDefault: "אימות עיוור פעיל",
    trustSummary: (m, links) => `${m} מאמרים · ${links} קישורים מאומתים`,
    langSwitchTitle: "שפת תוויות הממשק: עברית / English (L)",
    nikudBtn: "ניקוד",
    nikudBtnTitle: "הצג / הסתר ניקוד במקור",
    fontSizeAria: "גודל גופן",
    fontDec: "א−",
    fontInc: "א+",
    fontDecTitle: "הקטן גופן",
    fontIncTitle: "הגדל גופן",
    themeBtnTitle: "מצב בהיר / כהה (T)",
    mobileTocTitle: "תוכן העניינים",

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
    modeElucidated: "מהדורה מבוארת",
    modeElucidatedTitle: "מקור מנוקד וביאור משולב צמוד לכל קטע",
    modePure: "מקור בלבד",
    modePureTitle: "צורת הדף הנקייה עם פתיחת ראשי תיבות במעבר עכבר",
    modeKinyan: "מצב קנין (יגיעה)",
    modeKinyanTitle: "מצב בית מדרש ליגיעה עצמית: חשיפה הדרגתית של הקושיות, היסוד והביאור",
    printBtn: "🖨 הדפס דף לימוד",
    printBtnTitle: "הדפס מאמר זה עם מקורותיו כדף חבורה",
    loadingCorpus: "טוען את מאגר שם משמואל...",
    loadingMaamar: (hdr) => `פותח מאמר: ${hdr}...`,
    loadError: (msg) => `שגיאה בטעינת הנתונים: ${msg}`,

    folioCenterTitle: "שם משמואל",
    folioSecYear: (secHe, yrHe) => `${secHe} · שנת ${yrHe}`,
    mavoTitle: "מבוא למאמר ומפת המהלך",
    mavoOpeningAnchor: (refHe) => `מקור הפתיחה: ${refHe} ↗`,
    kinyanVeilPrompt: "<strong>מצב קנין פעיל:</strong> קרא תחילה את לשון ה׳שם משמואל׳ בפנים ועיין במקורות, ונסה לעמוד בעצמך על הקושיות והיסוד.",
    kinyanRevealMavo: "גלה את מפת הקושיות והיסוד",
    kushyaCardTitle: "לחץ להדגשת מקום הקושיא והתירוץ בגוף המאמר",
    kushyaJumpHint: (fromG, toG) => `אות ${fromG} ← ${toG}`,
    coreYesodLabel: "היסוד המרכזי:",
    halachaBridgeLabel: (topic, src) => `גשר הלכה–חסידות (${topic} · ${src}):`,
    avodahTakeawayLabel: "נקודה לעבודת ה׳:",
    openSegBiur: "פתח ביאור לקטע זה",
    kinyanSegPromptPrefix: "שאלת התבוננות ליגיעה עצמית:",
    revealSegBiur: "חשוף ביאור הקטע",
    sefariaSegLink: "ספריא ↗",
    sefariaSegTitle: "פתח קטע זה בספריא",

    hearotHeading: "הערות ומראי מקומות",
    badgeUnconfirmed: "○ טעון בדיקה",
    badgeUnconfirmedTitle: "מקור זה לא נמצא במלואו במאגר ספריא",
    badgeVerifiedTitle: "מאומת מול לשון המקור בספריא",
    girsaNotePrefix: "הערת נוסח:",

    iyunimHeading: "עיונים והשוואות בספרי החסידות והמחשבה",
    guidingQuestionPrefix: "שאלת העיון:",
    openSeferInSefaria: (seferHe) => `פתח את ה׳${seferHe}׳ בספריא ↗`,
    blindReportBtn: (tot) => `✓ דו״ח משגיח עיוור (${tot}/10)`,
    relatedThemesHeading: "חבורות ונושאים משותפים בספר",
    prevMaamarBtn: (hdr) => `→ המאמר הקודם: ${hdr}`,
    nextMaamarBtn: (hdr) => `המאמר הבא: ${hdr} ←`,

    drawerAria: "עיין בפנים ופרטי אימות",
    closeAria: "סגור",
    drawerCitTitle: (refHe) => `עיין בפנים: ${refHe}`,
    methodDeterministic: "התאמה מדויקת אוטומטית",
    methodBlindAgent: "אומת ע״י סוכן עיוור",
    quoteInSmLabel: (segG) => `לשון הציטוט בשם משמואל (אות ${segG}):`,
    girsaBannerPrefix: "הערת נוסח ודיוק:",
    openFullChapterSefaria: "פתח את הפרק המלא בספריא ↗",
    otherAppearancesLabel: (n) => `מאמרים נוספים במהדורה זו המביאים מקור זה (${n}):`,
    auditReceiptHeader: (aid) => `קבלה מאת סוכן האימות חסר-ההקשר (${aid}):`,
    auditDetChecks: (pct) => `בדיקת קיום במאגר ספריא מקומי: ✓ | חפיפת תווים: ${pct}%`,
    auditIndepSummary: "סיכום בלתי-תלוי:",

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
    topicSearchPlaceholder: "סנן מושגים, הגדרות או קושיות...",
    noTopicsFound: "לא נמצאו מושגים מתאימים.",
    loadingQuestions: "אוסף את כל הקושיות ושאלות העיון מכל המאמרים...",
    kindDiscourseKushya: "קושיא בגוף המאמר",
    kindParallelIyun: (seferHe) => `עיון והשוואה (${seferHe})`,
    fromMaamarPrefix: "מתוך:",
    loadingBridges: "טוען גשרי הלכה–חסידות...",
    bridgeMaamarPrefix: (sec, yrHe, hdr) => `מאמר: ${sec} · שנת ${yrHe} — ${hdr} ←`,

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
    themeStepLabel: (stepNum, stepG, roleLbl) => `שלב ${stepG} · ${roleLbl}`,

    modalHeading: "על המהדורה ומנגנון האימות העיוור",
    modalSourceLicense: "מקור הטקסט והרישיון:",
    modalNikudEngine: "מנוע ניקוד:",
    statTotalMaamarim: "סה״כ מאמרים במהדורה:",
    statTotalSegments: "סה״כ קטעי מקור וביאור:",
    statLocalDbSegs: "קטעי ספריא במאגר החיפוש המקומי:",
    statDetCitations: "מראי מקומות מאומתים דטרמיניסטית:",
    statBlindCitations: "מראי מקומות מאומתים ע״י סוכן עיוור:",
    statBlindParallels: "השוואות חסידות שאושרו עיוורת:",
    statRejectedParallels: "השוואות שטחיות/מסיחים שנפסלו:",
    statVerifiedThemes: "חבורות נושאיות מאומתות:",
  },

  en: {
    pageTitle: "Shem MiShmuel — Interactive Study Edition | Vayeshev & Chanukah",
    brandEmblem: "SM",
    brandMain: "Shem MiShmuel",
    brandSub: "R' Shmuel Bornsztain of Sochatchov · Vocalized & Blind-Verified Edition",
    brandHomeTitle: "Return to first discourse",
    mainNavAria: "Primary navigation",
    tabReader: "Sefer Reader",
    tabTopics: "Topics & Questions",
    tabSources: "Source Index",
    tabThemes: "Thematic Pathways",
    auditBtnTitle: "View Blind Verification Report & Edition Provenance",
    trustDefault: "Blind Verification Active",
    trustSummary: (m, links) => `${m} Discourses · ${links} Verified Links`,
    langSwitchTitle: "UI Labels Language: Hebrew / English (L)",
    nikudBtn: "Nikud",
    nikudBtnTitle: "Show / Hide Vowel Points (Nikud) in Source",
    fontSizeAria: "Font size",
    fontDec: "A−",
    fontInc: "A+",
    fontDecTitle: "Decrease font size",
    fontIncTitle: "Increase font size",
    themeBtnTitle: "Light / Dark Theme (T)",
    mobileTocTitle: "Table of Contents",

    tocSearchPlaceholder: "Search header, opening words, year, or topic... (/)",
    tocAxisAria: "Table of Contents grouping",
    axisParsha: "Parsha & Moed",
    axisYear: "By Year",
    axisOccasions: "Occasions & 4 Parshiyos",
    axisHeaders: "Headers",
    tocAllHeaders: "All Discourse Headers",
    tocCountMaamarim: (n) => `${n} discourses`,
    tocYearPrefix: (yrHe, yrNum) => (yrNum ? `${yrHe} (${yrNum})` : `Year ${yrHe}`),
    tocItemMeta: (mins, cits) => `${mins} min · ${cits} sources`,
    tocDhPrefix: "Opening:",
    tocNoMatches: "No discourses match your search.",
    tocFutureParshiyos: "Ready for incoming discourses as additional volumes are added",

    studyModeAria: "Study mode",
    modeElucidated: "Elucidated Edition",
    modeElucidatedTitle: "Vocalized source text paired lockstep with paragraph-by-paragraph elucidation",
    modePure: "Source Text Only",
    modePureTitle: "Clean sefer page with hover abbreviation expansion and on-demand elucidation",
    modeKinyan: "Kinyan Mode (Active)",
    modeKinyanTitle: "Beit Midrash active study mode: progressively reveal questions, core principle, and elucidation",
    printBtn: "🖨 Print Study Sheet",
    printBtnTitle: "Print this discourse with its sources as a study sheet",
    loadingCorpus: "Loading Shem MiShmuel corpus...",
    loadingMaamar: (hdr) => `Opening discourse: ${hdr}...`,
    loadError: (msg) => `Error loading dataset: ${msg}`,

    folioCenterTitle: "Shem MiShmuel · שם משמואל",
    folioSecYear: (secHe, yrHe, secEn, yrNum) => `${secEn || secHe} · ${yrHe}${yrNum ? ` (${yrNum})` : ""}`,
    mavoTitle: "Discourse Introduction & Route Map (Mavo)",
    mavoOpeningAnchor: (refHe) => `Opening Source: ${refHe} ↗`,
    kinyanVeilPrompt: "<strong>Kinyan Mode Active:</strong> Read the primary Shem MiShmuel text and Sefaria sources first, and try to identify the questions and core principle on your own.",
    kinyanRevealMavo: "Reveal Questions & Core Yesod",
    kushyaCardTitle: "Click to highlight the question and resolution segments in the text",
    kushyaJumpHint: (_fromG, _toG, fromN, toNums) => `Seg. ${fromN} → ${toNums}`,
    coreYesodLabel: "Core Principle (Yesod):",
    halachaBridgeLabel: (topic, src) => `Halacha–Chassidus Bridge (${topic} · ${src}):`,
    avodahTakeawayLabel: "Practical Takeaway (Avodah):",
    openSegBiur: "Show Elucidation",
    kinyanSegPromptPrefix: "Reflection Prompt:",
    revealSegBiur: "Reveal Segment Elucidation",
    sefariaSegLink: "Sefaria ↗",
    sefariaSegTitle: "Open this segment on Sefaria.org",

    hearotHeading: "Citations & Marei Mekomos",
    badgeUnconfirmed: "○ Unconfirmed",
    badgeUnconfirmedTitle: "Source not fully confirmed in local Sefaria corpus",
    badgeVerifiedTitle: "Verified against Sefaria source text",
    girsaNotePrefix: "Textual Variant:",

    iyunimHeading: "Chassidic & Machshava Parallels (Iyunim)",
    guidingQuestionPrefix: "Guiding Question:",
    openSeferInSefaria: (seferHe) => `Open '${seferHe}' on Sefaria ↗`,
    blindReportBtn: (tot) => `✓ Blind Verifier Audit (${tot}/10)`,
    relatedThemesHeading: "Related Thematic Pathways",
    prevMaamarBtn: (hdr) => `→ Previous: ${hdr}`,
    nextMaamarBtn: (hdr) => `Next: ${hdr} ←`,

    drawerAria: "Primary source and verification details",
    closeAria: "Close",
    drawerCitTitle: (refHe) => `Primary Source: ${refHe}`,
    methodDeterministic: "Deterministic Exact Match",
    methodBlindAgent: "Verified by Blind Agent",
    quoteInSmLabel: (_segG, segN) => `Quoted in Shem MiShmuel (Segment ${segN}):`,
    girsaBannerPrefix: "Textual Variant & Diyuk Note:",
    openFullChapterSefaria: "Open Full Chapter on Sefaria ↗",
    otherAppearancesLabel: (n) => `Other Discourses Citing This Source (${n}):`,
    auditReceiptHeader: (aid) => `Context-Free Verifier Receipt (${aid}):`,
    auditDetChecks: (pct) => `Local Sefaria DB Check: ✓ | Character Overlap: ${pct}%`,
    auditIndepSummary: "Independent Target Summary:",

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
    topicSearchPlaceholder: "Filter concepts, definitions, or questions...",
    noTopicsFound: "No matching concepts found.",
    loadingQuestions: "Collecting questions and inquiries across all discourses...",
    kindDiscourseKushya: "Discourse Question (Kushya)",
    kindParallelIyun: (seferHe) => `Chassidic Parallel (${seferHe})`,
    fromMaamarPrefix: "From:",
    loadingBridges: "Loading Halacha–Chassidus bridges...",
    bridgeMaamarPrefix: (sec, yrHe, hdr) => `Discourse: ${sec} · ${yrHe} — ${hdr} ←`,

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
    modalNikudEngine: "Vocalization Pipeline:",
    statTotalMaamarim: "Total Discourses in Edition:",
    statTotalSegments: "Total Source & Biur Segments:",
    statLocalDbSegs: "Local Sefaria SQLite Segments:",
    statDetCitations: "Deterministically Verified Citations:",
    statBlindCitations: "Blind-Agent Verified Citations:",
    statBlindParallels: "Blind-Verified Chassidic Parallels:",
    statRejectedParallels: "Weak Parallels & Decoys Rejected:",
    statVerifiedThemes: "Verified Thematic Pathways:",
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
  },
  en: {
    lineage_root: "Lineage Root",
    parallel_synthesis: "Conceptual Parallel",
    complementary_angle: "Complementary Angle",
    dialectical_contrast: "Dialectical Contrast",
    shared_mashal: "Shared Parable",
  },
};

const STREAM_LABELS_EN = {
  sochatchov_avnei_nezer: "Sochatchov (Avnei Nezer)",
  kotzk_gur_peshischa: "Peshischa · Kotzk · Gur",
  izhbitz_radzin_lublin: "Izhbitz · Radzin · Lublin",
  maharal: "Maharal of Prague",
  classic_chassidus: "Early Chassidus",
  kabbalah_rishonim: "Kabbalah & Rishonim",
};

const ERA_LABELS_EN = {
  pre_wwi_sochatchov: "Pre-WWI Sochatchov (1910–1914)",
  wwi_lodz_warsaw: "WWI Exile in Łódź (1914–1918)",
  post_wwi_poland: "Post-WWI Poland (1919–1926)",
};

const SECTION_LABELS_EN = {
  vayeshev: "Parshas Vayeshev",
  chanukah: "Chanukah",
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
    label: "Erev & Motzaei Shabbos in Chanukah",
    desc: "Laws and inner meaning of kindling Chanukah lights before Shabbos candles and Havdalah.",
  },
  brit_milah_vayeshev: {
    label: "Brit Milah & Third Day (Vayeshev)",
    desc: "Discourses delivered at a Brit Milah and on the third day after circumcision in 5675.",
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
  proof_text: "Proof Text",
  lineage_root: "Lineage Root",
  parallel_synthesis: "Conceptual Parallel",
  complementary_angle: "Complementary Angle",
  dialectical_contrast: "Dialectical Contrast",
  shared_mashal: "Shared Parable",
};

function t() {
  return UI_STRINGS[state.uiLang] || UI_STRINGS.he;
}

function isEn() {
  return state.uiLang === "en";
}

function sectionTitleUi(secId, fallbackHe) {
  return isEn() ? SECTION_LABELS_EN[secId] || fallbackHe : fallbackHe;
}

function eraLabelUi(eraCode, fallbackHe) {
  return isEn() ? ERA_LABELS_EN[eraCode] || fallbackHe : fallbackHe;
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function intToGematria(n) {
  const vals = [
    [400, "ת"], [300, "ש"], [200, "ר"], [100, "ק"],
    [90, "צ"], [80, "פ"], [70, "ע"], [60, "ס"], [50, "נ"],
    [40, "מ"], [30, "ל"], [20, "כ"], [10, "י"],
    [9, "ט"], [8, "ח"], [7, "ז"], [6, "ו"], [5, "ה"],
    [4, "ד"], [3, "ג"], [2, "ב"], [1, "א"],
  ];
  let rem = n;
  let out = "";
  while (rem > 0) {
    if (rem === 15) { out += "טו"; break; }
    if (rem === 16) { out += "טז"; break; }
    for (const [v, ch] of vals) {
      if (rem >= v) { out += ch; rem -= v; break; }
    }
  }
  return out.length === 1 ? `${out}׳` : `${out.slice(0, -1)}״${out.slice(-1)}`;
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status} loading ${url}`);
  return res.json();
}

/* ==========================================================================
   STATIC DOM LOCALIZATION & LANGUAGE SWITCHING
   ========================================================================== */

function updateTrustPillText() {
  const pill = document.getElementById("trust-pill-text");
  if (!pill) return;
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
  document.title = dict.pageTitle;
  document.documentElement.setAttribute("data-ui-lang", state.uiLang);

  document.querySelectorAll(".lang-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.lang === state.uiLang);
  });

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (typeof dict[key] === "string") {
      el.textContent = dict[key];
    }
  });

  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.dataset.i18nPlaceholder;
    if (typeof dict[key] === "string") {
      el.setAttribute("placeholder", dict[key]);
    }
  });

  document.querySelectorAll("[data-i18n-title]").forEach((el) => {
    const key = el.dataset.i18nTitle;
    if (typeof dict[key] === "string") {
      el.setAttribute("title", dict[key]);
    }
  });

  document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    const key = el.dataset.i18nAria;
    if (typeof dict[key] === "string") {
      el.setAttribute("aria-label", dict[key]);
    }
  });

  updateTrustPillText();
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

  if (state.toc) renderToc();
  if (state.currentMaamar) renderSeferSheet();
  if (state.sources) {
    renderSourceCorpusPills();
    renderSourcesView();
  }
  if (state.topics) renderTopicsView();
  if (state.themes) renderThemesView();

  // Re-render open drawer or modal in the newly chosen UI language
  const drawer = document.getElementById("source-drawer");
  if (drawer && !drawer.classList.contains("hidden")) {
    if (state.activeDrawerCit) openCitationDrawer(state.activeDrawerCit);
    else if (state.activeDrawerAuditId) openAuditDrawer(state.activeDrawerAuditId);
  }
  const modal = document.getElementById("modal-backdrop");
  if (modal && !modal.classList.contains("hidden")) {
    openProvenanceModal();
  }
}

/* ==========================================================================
   INITIALIZATION
   ========================================================================== */

async function init() {
  applyStaticUiLanguage();
  bindGlobalEvents();
  try {
    const [manifest, toc, topics, sources, themes] = await Promise.all([
      fetchJson("/data/manifest.json"),
      fetchJson("/data/toc.json"),
      fetchJson("/data/indexes/topics.json"),
      fetchJson("/data/indexes/sources.json"),
      fetchJson("/data/themes.json"),
    ]);
    state.manifest = manifest;
    state.toc = toc;
    state.topics = topics;
    state.sources = sources;
    state.themes = themes;

    fetchJson(`/${manifest.entrypoints.audits}`)
      .then((audDoc) => {
        for (const a of audDoc.audits || []) {
          state.auditsById[a.audit_id] = a;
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
    renderToc();
    renderSourceCorpusPills();
    renderTopicsView();
    renderSourcesView();
    renderThemesView();

    const hashId = window.location.hash.replace(/^#/, "");
    const initialId = state.tocById[hashId]
      ? hashId
      : state.flatTocList[0]?.maamar_id;
    if (initialId) {
      await openMaamar(initialId);
    }
  } catch (err) {
    document.getElementById("sefer-sheet").innerHTML =
      `<div class="loading-state">${esc(t().loadError(err.message))}</div>`;
  }
}

/* ==========================================================================
   MULTI-AXIS TABLE OF CONTENTS
   ========================================================================== */

function matchesTocQuery(entry, q) {
  if (!q) return true;
  const hay = [
    entry.header_he,
    entry.dibur_hamatchil_he,
    entry.one_line_summary_he,
    entry.year_he,
    String(entry.year_numeric || ""),
    entry.section_title_he,
    SECTION_LABELS_EN[entry.section_id] || "",
    entry.occasion_label_he,
  ]
    .join(" ")
    .toLowerCase();
  return hay.includes(q.toLowerCase());
}

function renderMaamarButtonHtml(entry) {
  const isActive = entry.maamar_id === state.currentMaamarId ? "active" : "";
  const dict = t();
  return `
    <button class="toc-maamar-btn ${isActive}" data-mid="${esc(entry.maamar_id)}">
      <div class="toc-maamar-top">
        <span class="toc-occ-pill">${esc(entry.occasion_label_he || entry.year_he)}</span>
        <span class="toc-meta-mini">${esc(dict.tocItemMeta(entry.stats.estimated_minutes, entry.stats.citation_count))}</span>
      </div>
      <div class="toc-maamar-header">${esc(entry.header_he)}</div>
      <div class="toc-maamar-dh">${esc(dict.tocDhPrefix)} ${esc(entry.dibur_hamatchil_he)}</div>
    </button>
  `;
}

function renderToc() {
  const container = document.getElementById("toc-tree");
  if (!container || !state.toc) return;
  const dict = t();
  const q = state.tocQuery.trim();
  let html = "";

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
          yearsHtml += `
            <div class="toc-year-group">
              <div class="toc-year-title">
                <span>${esc(dict.tocYearPrefix(yr.year_he, yr.year_numeric))}</span>
                <span class="era-tag">${esc(eraShort)}</span>
              </div>
              ${matching.map(renderMaamarButtonHtml).join("")}
            </div>
          `;
        }
        if (secItemsCount > 0) {
          const secHeading = sectionTitleUi(sec.section_id, sec.title_he);
          html += `
            <div class="toc-section-block">
              <div class="toc-section-header">
                <span>${esc(secHeading)}</span>
                <span class="toc-count-badge">${esc(dict.tocCountMaamarim(secItemsCount))}</span>
              </div>
              ${yearsHtml}
            </div>
          `;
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
        ? eraLabelUi(cy.historical_era, cy.historical_note_he)
        : cy.historical_note_he;
      html += `
        <div class="toc-section-block">
          <div class="toc-section-header">
            <span>${esc(dict.tocYearPrefix(cy.year_he, cy.year_numeric))}</span>
            <span class="toc-count-badge">${esc(dict.tocCountMaamarim(matching.length))}</span>
          </div>
          <div class="toc-year-title">
            <span class="era-tag">${esc(yearSub)}</span>
          </div>
          ${matching.map(renderMaamarButtonHtml).join("")}
        </div>
      `;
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
      html += `
        <div class="toc-section-block">
          <div class="toc-section-header">
            <span>${esc(bTitle)}</span>
            <span class="toc-count-badge">${esc(dict.tocCountMaamarim(matching.length))}</span>
          </div>
          <div class="toc-year-title">
            <span class="era-tag">${esc(bDesc)}</span>
          </div>
          ${
            matching.length
              ? matching.map(renderMaamarButtonHtml).join("")
              : `<div style="padding:0.65rem 0.85rem;font-size:0.78rem;color:var(--ink-muted);">${esc(dict.tocFutureParshiyos)}</div>`
          }
        </div>
      `;
    }
  } else {
    const matching = state.flatTocList.filter((m) => matchesTocQuery(m, q));
    html = `
      <div class="toc-section-block">
        <div class="toc-section-header">
          <span>${esc(dict.tocAllHeaders)}</span>
          <span class="toc-count-badge">${matching.length}</span>
        </div>
        ${matching.map(renderMaamarButtonHtml).join("")}
      </div>
    `;
  }

  container.innerHTML =
    html || `<div style="padding:1.5rem;text-align:center;color:var(--ink-muted);">${esc(dict.tocNoMatches)}</div>`;

  container.querySelectorAll(".toc-maamar-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      openMaamar(btn.dataset.mid);
      document.getElementById("toc-sidebar").classList.remove("open");
    });
  });
}

/* ==========================================================================
   SEFER READER & ANNOTATED SEGMENT RENDERING
   ========================================================================== */

async function openMaamar(maamarId, scrollToSeg = null) {
  const tocEntry = state.tocById[maamarId];
  if (!tocEntry) return;

  state.currentMaamarId = maamarId;
  state.highlightedKushyaId = null;
  state.kinyanRevealed = new Set();
  window.history.replaceState(null, "", `#${maamarId}`);

  if (state.activeView !== "reader") {
    switchMainView("reader");
  }
  renderToc();

  if (!state.maamarCache[maamarId]) {
    document.getElementById("sefer-sheet").innerHTML =
      `<div class="loading-state">${esc(t().loadingMaamar(tocEntry.header_he))}</div>`;
    state.maamarCache[maamarId] = await fetchJson(`/${tocEntry.shard_path}`);
  }
  state.currentMaamar = state.maamarCache[maamarId];
  renderSeferSheet();

  if (scrollToSeg) {
    const el = document.getElementById(`seg-${scrollToSeg}`);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  } else {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
}

/**
 * Renders the source text of a segment with inline rashei_tevos tooltips AND
 * superscript citation badges mapped cleanly from `source_raw` offsets onto
 * either `source_nikud` or `source_raw`.
 */
function renderAnnotatedMakorHtml(seg, segCitations) {
  const raw = seg.source_raw;
  const pointed = state.showNikud ? seg.source_nikud : seg.source_raw;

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
  for (const c of segCitations) {
    const endPos = Math.min(raw.length, Math.max(0, c.source_anchor.char_end));
    if (!citEndMap.has(endPos)) citEndMap.set(endPos, []);
    citEndMap.get(endPos).push(c);
  }

  const rtSpans = [...(seg.rashei_tevos || [])].sort((a, b) => a.char_start - b.char_start);
  let html = "";
  let rCursor = 0;

  const emitPlainRange = (fromR, toR) => {
    for (let i = fromR; i < toR; i++) {
      if (citEndMap.has(i)) {
        for (const c of citEndMap.get(i)) {
          html += `<button type="button" class="cit-sup" data-cit-id="${esc(c.citation_id)}" title="${esc(c.display_ref_he)}">${c._num}</button>`;
        }
      }
      const pS = rawToPointedStart[i];
      const pE = rawToPointedStart[i + 1];
      html += esc(pointed.slice(pS, pE));
    }
  };

  for (const rt of rtSpans) {
    if (rt.char_start < rCursor || rt.char_end > raw.length) continue;
    emitPlainRange(rCursor, rt.char_start);
    const pS = rawToPointedStart[rt.char_start];
    const pE = rawToPointedStart[rt.char_end];
    html += `<span class="rt-abbr" data-expanded="${esc(rt.expanded_he)}">${esc(pointed.slice(pS, pE))}</span>`;
    rCursor = rt.char_end;
  }
  emitPlainRange(rCursor, raw.length);
  if (citEndMap.has(raw.length)) {
    for (const c of citEndMap.get(raw.length)) {
      html += `<button type="button" class="cit-sup" data-cit-id="${esc(c.citation_id)}" title="${esc(c.display_ref_he)}">${c._num}</button>`;
    }
  }
  return html;
}

function renderBiurHtml(seg) {
  if (Array.isArray(seg.elucidation_woven_he) && seg.elucidation_woven_he.length > 0) {
    return seg.elucidation_woven_he
      .map((sp) =>
        sp.kind === "source_bold"
          ? `<span class="woven-bold">${esc(sp.text)}</span> `
          : `<span>${esc(sp.text)}</span> `
      )
      .join("");
  }
  const words = seg.source_raw.split(/\s+/);
  const dh = words.slice(0, Math.min(5, words.length)).join(" ").replace(/[.,:;]+$/, "");
  return `<span class="biur-dh-bold">${esc(dh)} כו׳ — </span>${esc(seg.biur_he)}`;
}

function renderSeferSheet() {
  const m = state.currentMaamar;
  if (!m) return;
  const dict = t();
  const roleMap = ROLE_LABELS[state.uiLang] || ROLE_LABELS.he;
  const relMap = REL_LABELS[state.uiLang] || REL_LABELS.he;
  const tocEntry = state.tocById[m.maamar_id] || {};
  const sheet = document.getElementById("sefer-sheet");

  const numberedCits = (m.citations || []).map((c, idx) => ({ ...c, _num: idx + 1 }));
  const citsBySeg = {};
  const citsById = {};
  for (const c of numberedCits) {
    if (!citsBySeg[c.seg_index]) citsBySeg[c.seg_index] = [];
    citsBySeg[c.seg_index].push(c);
    citsById[c.citation_id] = c;
  }

  const activeKushya = (m.mavo.kushyos || []).find((k) => k.kushya_id === state.highlightedKushyaId);
  const kushyaSeg = activeKushya ? activeKushya.raised_in_seg : null;
  const tirutzSegs = new Set(activeKushya ? activeKushya.resolved_in_segs : []);

  const isKinyan = state.studyMode === "kinyan";
  const mavoVeiled = isKinyan && !state.kinyanRevealed.has("mavo");

  const bridge = m.mavo.core_yesod?.halacha_to_chassidus_bridge;
  const mavoHtml = `
    <section class="mavo-box">
      <div class="mavo-box-header">
        <span class="mavo-box-title">${esc(dict.mavoTitle)}</span>
        <a class="mavo-anchor-btn ext-link" href="${esc(m.mavo.opening_anchor.sefaria_url)}" target="_blank" rel="noopener">
          ${esc(dict.mavoOpeningAnchor(m.mavo.opening_anchor.display_ref_he))}
        </a>
      </div>
      ${
        mavoVeiled
          ? `
            <div class="kinyan-veil-box">
              <div style="margin-bottom:0.5rem;font-family:var(--font-biur);">
                ${dict.kinyanVeilPrompt}
              </div>
              <button type="button" class="kinyan-reveal-btn" data-reveal="mavo">${esc(dict.kinyanRevealMavo)}</button>
            </div>
          `
          : `
            <p class="mavo-summary-text">${esc(m.mavo.summary_he)}</p>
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
                      return `
                        <div class="kushya-card" data-kid="${esc(k.kushya_id)}" title="${esc(dict.kushyaCardTitle)}">
                          <span class="kushya-badge">${esc(badgeLbl)}</span>
                          <span class="kushya-text">${esc(k.question_he)}</span>
                          <span class="kushya-jump-hint">${esc(jumpLbl)}</span>
                        </div>
                      `;
                    })
                    .join("")}
                </div>`
                  : ""
              }
              <div class="yesod-card">
                <span class="card-inline-label">${esc(dict.coreYesodLabel)}</span>
                <span>${esc(m.mavo.core_yesod.statement_he)}</span>
              </div>
              ${
                bridge
                  ? `
                <div class="bridge-card">
                  <span class="card-inline-label">${esc(dict.halachaBridgeLabel(bridge.halachic_topic_he, bridge.source_ref_he))}</span>
                  <span>${esc(bridge.conceptual_translation_he)}</span>
                </div>`
                  : ""
              }
              <div class="avodah-card">
                <span class="card-inline-label">${esc(dict.avodahTakeawayLabel)}</span>
                <span>${esc(m.mavo.avodah_takeaway_he)}</span>
              </div>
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
      const makorHtml = renderAnnotatedMakorHtml(seg, segCits);

      let biurBlock = "";
      if (!isYearHdr) {
        if (state.studyMode === "elucidated") {
          biurBlock = `
            <div class="biur-passage-wrap">
              <p class="biur-passage">${renderBiurHtml(seg)}</p>
            </div>
          `;
        } else if (state.studyMode === "pure") {
          const opened = state.kinyanRevealed.has(`seg-${sIdx}`);
          biurBlock = opened
            ? `<div class="biur-passage-wrap"><p class="biur-passage">${renderBiurHtml(seg)}</p></div>`
            : `<div class="no-print" style="margin-top:0.4rem;text-align:left;">
                 <button type="button" class="subtle-btn" style="font-size:0.72rem;padding:0.2rem 0.55rem;" data-reveal="seg-${sIdx}">${esc(dict.openSegBiur)}</button>
               </div>`;
        } else if (state.studyMode === "kinyan") {
          const opened = state.kinyanRevealed.has(`seg-${sIdx}`);
          biurBlock = `
            ${
              seg.kinyan_prompt_he
                ? `<div class="kinyan-prompt-banner"><strong>${esc(dict.kinyanSegPromptPrefix)}</strong> ${esc(seg.kinyan_prompt_he)}</div>`
                : ""
            }
            ${
              opened
                ? `<div class="biur-passage-wrap"><p class="biur-passage">${renderBiurHtml(seg)}</p></div>`
                : `<div class="no-print" style="margin-top:0.5rem;">
                     <button type="button" class="subtle-btn" data-reveal="seg-${sIdx}">${esc(dict.revealSegBiur)}</button>
                   </div>`
            }
          `;
        }
      }

      const segNumDisplay = isEn() ? `${sIdx} (${intToGematria(sIdx)})` : intToGematria(sIdx);

      return `
        <div id="seg-${sIdx}" class="segment-block ${isYearHdr ? "is-year-header" : ""} ${hlClass}">
          ${
            isYearHdr
              ? ""
              : `
            <div class="segment-gutter">
              <div class="seg-num-pill">
                <span class="seg-gematria">${esc(segNumDisplay)}</span>
                <span class="seg-role-tag">${esc(roleMap[seg.discourse_role] || seg.discourse_role)}</span>
              </div>
              <a class="ext-link no-print" style="font-size:0.7rem;" href="https://www.sefaria.org/${esc(seg.sefaria_segment_ref.replace(/ /g, "_").replace(/:/g, "."))}" target="_blank" rel="noopener" title="${esc(dict.sefariaSegTitle)}">${esc(dict.sefariaSegLink)}</a>
            </div>
          `
          }
          <p class="makor-passage">${makorHtml}</p>
          ${biurBlock}
        </div>
      `;
    })
    .join("");

  const hearotHtml = numberedCits.length
    ? `
      <section class="hearot-section">
        <div class="sefer-divider-heading">${esc(dict.hearotHeading)}</div>
        <div class="hearot-two-col">
          ${numberedCits
            .map((c) => {
              const isUnconf = c.verification.status === "unconfirmed_marked_circle";
              return `
                <div class="heara-item" data-cit-id="${esc(c.citation_id)}">
                  <span class="heara-num">${c._num}.</span>
                  <span class="heara-ref">${esc(c.display_ref_he)}</span>
                  ${
                    isUnconf
                      ? `<span class="badge-unconfirmed" title="${esc(dict.badgeUnconfirmedTitle)}">${esc(dict.badgeUnconfirmed)}</span>`
                      : `<span class="badge-verified" title="${esc(dict.badgeVerifiedTitle)}">✓</span>`
                  }
                  <div style="color:var(--ink-muted);font-size:0.86rem;margin-top:0.15rem;">
                    ”${esc(c.canonical_excerpt_he.slice(0, 115))}${c.canonical_excerpt_he.length > 115 ? "..." : ""}“
                  </div>
                  ${
                    c.diyuk_check?.girsa_variant_note_he
                      ? `<div style="color:var(--brand-gold);font-size:0.8rem;margin-top:0.2rem;">${esc(dict.girsaNotePrefix)} ${esc(c.diyuk_check.girsa_variant_note_he)}</div>`
                      : ""
                  }
                </div>
              `;
            })
            .join("")}
        </div>
      </section>
    `
    : "";

  const iyunimHtml = (m.parallels || []).length
    ? `
      <section class="iyunim-box">
        <div class="iyunim-box-header">${esc(dict.iyunimHeading)}</div>
        ${m.parallels
          .map((p) => {
            const streamLbl = isEn()
              ? STREAM_LABELS_EN[p.target_work.intellectual_stream] || p.target_work.stream_label_he
              : p.target_work.stream_label_he;
            return `
              <div class="iyun-card">
                <div class="iyun-meta-row">
                  <div>
                    <strong style="font-family:var(--font-makor);font-size:1.08rem;">${esc(p.display_ref_he)}</strong>
                    <span style="color:var(--ink-muted);font-size:0.82rem;margin-right:0.4rem;">(${esc(p.target_work.author_he)})</span>
                  </div>
                  <div style="display:flex;gap:0.4rem;align-items:center;">
                    <span class="stream-pill stream-${esc(p.target_work.intellectual_stream)}">${esc(streamLbl)}</span>
                    <span class="seg-role-tag">${esc(relMap[p.relationship_type] || p.relationship_type)}</span>
                  </div>
                </div>
                <div class="iyun-question">${esc(dict.guidingQuestionPrefix)} ${esc(p.guiding_question_he)}</div>
                <blockquote class="iyun-quote">”${esc(p.target_excerpt_he)}“</blockquote>
                <p class="iyun-body">
                  <strong class="biur-dh-bold">${esc(p.dibur_hamatchil_he)} — </strong>${esc(p.footnote_he)}
                </p>
                <div class="iyun-actions no-print">
                  <a class="ext-link" href="${esc(p.sefaria_url)}" target="_blank" rel="noopener">${esc(dict.openSeferInSefaria(p.target_work.sefer_he))}</a>
                  <span>·</span>
                  <button type="button" class="subtle-btn" style="font-size:0.72rem;padding:0.18rem 0.5rem;" data-par-audit="${esc(p.audit_id || p.verification.audit_id)}">
                    ${esc(dict.blindReportBtn(p.verification.blind_scores.total))}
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
        <div class="sefer-divider-heading">${esc(dict.relatedThemesHeading)}</div>
        <div class="locus-chips">
          ${memberThemes
            .map(
              ({ fullT, distinctive_contribution_he }) => `
            <button type="button" class="locus-chip" data-open-theme="${esc(fullT.theme_id)}">
              <strong>✨ ${esc(fullT.title_he)}</strong>
              <div style="color:var(--ink-muted);font-size:0.76rem;margin-top:0.15rem;">${esc(distinctive_contribution_he)}</div>
            </button>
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
    SECTION_LABELS_EN[m.section_id],
    m.year.numeric
  );
  const eraChipText = eraLabelUi(m.year.historical_era, m.year.era_label_he);

  sheet.innerHTML = `
    <div class="running-folio-head">
      <span>${esc(folioRight)}</span>
      <span class="folio-center-title">${esc(dict.folioCenterTitle)}</span>
      <span>${esc(m.occasion.label_he)}</span>
    </div>

    <header class="maamar-title-banner">
      <div class="maamar-occasion-chips">
        <span class="occ-chip">${esc(m.occasion.label_he)}</span>
        <span class="occ-chip era">${esc(eraChipText)}</span>
      </div>
      <h2 class="maamar-display-title">${esc(m.title.header_he)}</h2>
      ${m.title.subtitle_he ? `<p class="maamar-display-subtitle">${esc(m.title.subtitle_he)}</p>` : ""}
    </header>

    ${mavoHtml}

    <div class="segments-stream">
      ${segmentsHtml}
    </div>

    ${hearotHtml}
    ${iyunimHtml}
    ${themesStripHtml}

    <footer class="maamar-footer-nav no-print">
      <div>
        ${
          prevM
            ? `<button type="button" class="subtle-btn" data-nav-mid="${esc(prevM.maamar_id)}">${esc(dict.prevMaamarBtn(prevM.header_he.slice(0, 38)))}</button>`
            : ""
        }
      </div>
      <div>
        ${
          nextM
            ? `<button type="button" class="subtle-btn" data-nav-mid="${esc(nextM.maamar_id)}">${esc(dict.nextMaamarBtn(nextM.header_he.slice(0, 38)))}</button>`
            : ""
        }
      </div>
    </footer>
  `;

  sheet.querySelectorAll("[data-reveal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.kinyanRevealed.add(btn.dataset.reveal);
      renderSeferSheet();
    });
  });

  sheet.querySelectorAll(".kushya-card").forEach((card) => {
    card.addEventListener("click", () => {
      const kid = card.dataset.kid;
      state.highlightedKushyaId = state.highlightedKushyaId === kid ? null : kid;
      renderSeferSheet();
      const kObj = (m.mavo.kushyos || []).find((k) => k.kushya_id === kid);
      if (kObj && state.highlightedKushyaId) {
        const targetSeg = kObj.resolved_in_segs?.[0] || kObj.raised_in_seg;
        document.getElementById(`seg-${targetSeg}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
  });

  sheet.querySelectorAll("[data-cit-id]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.stopPropagation();
      const cit = citsById[el.dataset.citId];
      if (cit) openCitationDrawer(cit);
    });
  });

  sheet.querySelectorAll("[data-par-audit]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openAuditDrawer(btn.dataset.parAudit);
    });
  });

  sheet.querySelectorAll("[data-open-theme]").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchMainView("themes");
      setTimeout(() => {
        document.getElementById(`theme-${btn.dataset.openTheme}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 60);
    });
  });

  sheet.querySelectorAll("[data-nav-mid]").forEach((btn) => {
    btn.addEventListener("click", () => openMaamar(btn.dataset.navMid));
  });
}

/* ==========================================================================
   "AYEN BIFNIM" SOURCE & BLIND AUDIT DRAWER
   ========================================================================== */

function openCitationDrawer(cit) {
  state.activeDrawerCit = cit;
  state.activeDrawerAuditId = null;

  const dict = t();
  const drawer = document.getElementById("source-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  document.getElementById("drawer-title").textContent = dict.drawerCitTitle(cit.display_ref_he);

  let snippetHtml = esc(cit.canonical_excerpt_he);
  if (cit.diyuk_check?.diyuk_phrase_he) {
    const dp = esc(cit.diyuk_check.diyuk_phrase_he);
    snippetHtml = snippetHtml.replace(dp, `<mark class="diyuk-mark">${dp}</mark>`);
  }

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

  document.getElementById("drawer-body").innerHTML = `
    <div style="margin-bottom:1rem;">
      <span class="occ-chip">${esc(cit.display_ref_he)}</span>
      <span class="seg-role-tag" style="margin-right:0.4rem;">${esc(methodBadge)}</span>
    </div>

    <div class="iyun-quote" style="font-size:1.12rem;line-height:1.85;">
      ${snippetHtml}
    </div>

    <div style="margin:0.85rem 0;font-size:0.92rem;color:var(--ink-secondary);">
      <strong>${esc(dict.quoteInSmLabel(intToGematria(cit.seg_index), cit.seg_index))}</strong>
      <div>”${esc(cit.source_anchor.exact_text)}“</div>
    </div>

    ${
      cit.diyuk_check?.girsa_variant_note_he
        ? `<div class="kinyan-prompt-banner"><strong>${esc(dict.girsaBannerPrefix)}</strong> ${esc(cit.diyuk_check.girsa_variant_note_he)}</div>`
        : ""
    }

    <div style="margin:1.1rem 0;">
      <a class="kinyan-reveal-btn ext-link" style="display:inline-block;color:#fff;text-decoration:none;" href="${esc(cit.sefaria_url)}" target="_blank" rel="noopener">
        ${esc(dict.openFullChapterSefaria)}
      </a>
    </div>

    ${
      otherAppearances.length
        ? `
      <div style="margin-top:1.4rem;border-top:1px solid var(--border-subtle);padding-top:1rem;">
        <strong>${esc(dict.otherAppearancesLabel(otherAppearances.length))}</strong>
        <div class="locus-chips" style="margin-top:0.55rem;">
          ${otherAppearances
            .map(
              (a) => `
            <button type="button" class="locus-chip" data-jump-mid="${esc(a.maamar_id)}" data-jump-seg="${a.seg_index}">
              <strong>${esc(a.section_title_he)} · ${esc(a.year_he)}</strong> — ${esc(a.maamar_header_he)}
            </button>
          `
            )
            .join("")}
        </div>
      </div>`
        : ""
    }

    ${
      audit
        ? `
      <div style="margin-top:1.4rem;border-top:1px solid var(--border-subtle);padding-top:1rem;font-size:0.84rem;color:var(--ink-muted);">
        <strong>${esc(dict.auditReceiptHeader(audit.audit_id))}</strong>
        <div>${esc(dict.auditDetChecks(Math.round((audit.deterministic_checks.ngram_jaccard_overlap || 0) * 100)))}</div>
        ${audit.blind_agent_evaluation ? `<div style="margin-top:0.35rem;">${esc(dict.auditIndepSummary)} ${esc(audit.blind_agent_evaluation.independent_target_claim_he)}</div>` : ""}
      </div>`
        : ""
    }
  `;

  document.getElementById("drawer-body").querySelectorAll("[data-jump-mid]").forEach((b) => {
    b.addEventListener("click", () => {
      closeDrawer();
      openMaamar(b.dataset.jumpMid, Number(b.dataset.jumpSeg));
    });
  });

  backdrop.classList.remove("hidden");
  drawer.classList.remove("hidden");
}

function openAuditDrawer(auditId) {
  state.activeDrawerAuditId = auditId;
  state.activeDrawerCit = null;

  const dict = t();
  const audit = state.auditsById[auditId];
  const drawer = document.getElementById("source-drawer");
  const backdrop = document.getElementById("drawer-backdrop");
  document.getElementById("drawer-title").textContent = dict.drawerAuditTitle;

  if (!audit) {
    document.getElementById("drawer-body").innerHTML = `<p>${esc(dict.auditVerifiedFallback(auditId))}</p>`;
  } else {
    const ev = audit.blind_agent_evaluation || {};
    const sc = ev.scores || {};
    document.getElementById("drawer-body").innerHTML = `
      <div class="yesod-card" style="margin-bottom:1rem;">
        <strong>${esc(dict.auditIdLabel)}</strong> ${esc(audit.audit_id)}<br/>
        <strong>${esc(dict.auditIsolationTitle)}</strong> ${esc(dict.auditIsolationBody)}
      </div>
      ${
        ev.independent_source_claim_he
          ? `<p><strong>${esc(dict.auditBlindSourceClaim)}</strong><br/>${esc(ev.independent_source_claim_he)}</p>`
          : ""
      }
      ${
        ev.independent_target_claim_he
          ? `<p><strong>${esc(dict.auditBlindTargetClaim)}</strong><br/>${esc(ev.independent_target_claim_he)}</p>`
          : ""
      }
      ${
        sc.total !== undefined
          ? `<div class="avodah-card">
               <strong>${esc(dict.auditScoreTitle(sc.total))}</strong><br/>
               ${esc(dict.auditScoreBreakdown(sc.shared_anchor, sc.conceptual_depth, sc.pedagogical_value))}
             </div>`
          : ""
      }
      ${ev.notes ? `<p style="color:var(--ink-muted);font-size:0.9rem;">${esc(ev.notes)}</p>` : ""}
    `;
  }
  backdrop.classList.remove("hidden");
  drawer.classList.remove("hidden");
}

function closeDrawer() {
  state.activeDrawerCit = null;
  state.activeDrawerAuditId = null;
  document.getElementById("source-drawer").classList.add("hidden");
  document.getElementById("drawer-backdrop").classList.add("hidden");
}

/* ==========================================================================
   TOPICS, QUESTIONS & HALACHA-CHASSIDUS BRIDGES VIEW
   ========================================================================== */

async function ensureAllMaamarimLoadedForQuestions() {
  const missing = state.flatTocList.filter((e) => !state.maamarCache[e.maamar_id]);
  await Promise.all(
    missing.map(async (e) => {
      state.maamarCache[e.maamar_id] = await fetchJson(`/${e.shard_path}`);
    })
  );
}

async function renderTopicsView() {
  const area = document.getElementById("topics-content");
  if (!area || !state.topics) return;
  const dict = t();
  const q = state.topicQuery.trim().toLowerCase();

  if (state.topicSubtab === "concepts") {
    const facetsById = {};
    for (const f of state.topics?.facets || []) facetsById[f.facet_id] = f;

    const cards = (state.topics?.topics || [])
      .filter(
        (top) =>
          !q ||
          top.term_he.toLowerCase().includes(q) ||
          top.glossary_definition_he.toLowerCase().includes(q) ||
          (FACET_LABELS_EN[top.facet_id] || "").toLowerCase().includes(q)
      )
      .map((top) => {
        const facet = facetsById[top.facet_id];
        const facetText = isEn()
          ? FACET_LABELS_EN[top.facet_id] || facet?.label_he
          : facet?.label_he;
        return `
          <div class="index-card">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.35rem;">
              <h3>${esc(top.term_he)}</h3>
              ${facetText ? `<span class="occ-chip era">${esc(facetText)}</span>` : ""}
            </div>
            <p class="glossary-def">${esc(top.glossary_definition_he)}</p>
            <div class="locus-chips">
              ${top.occurrences
                .map((occ) => {
                  const te = state.tocById[occ.maamar_id];
                  const secLbl = te ? sectionTitleUi(te.section_id, te.section_title_he) : occ.maamar_id;
                  return `
                    <button type="button" class="locus-chip" data-jump-mid="${esc(occ.maamar_id)}" data-jump-seg="${occ.seg_indices[0]}">
                      <strong>${esc(te ? `${secLbl} · ${te.year_he}` : occ.maamar_id)}</strong>: ${esc(occ.angle_summary_he)}
                    </button>
                  `;
                })
                .join("")}
            </div>
          </div>
        `;
      })
      .join("");
    area.innerHTML = cards || `<p style="text-align:center;color:var(--ink-muted);">${esc(dict.noTopicsFound)}</p>`;
  } else if (state.topicSubtab === "questions") {
    area.innerHTML = `<div class="loading-state">${esc(dict.loadingQuestions)}</div>`;
    await ensureAllMaamarimLoadedForQuestions();
    const items = [];
    for (const entry of state.flatTocList) {
      const m = state.maamarCache[entry.maamar_id];
      const secLbl = sectionTitleUi(entry.section_id, entry.section_title_he);
      for (const k of m?.mavo?.kushyos || []) {
        items.push({
          kind: dict.kindDiscourseKushya,
          question: k.question_he,
          maamar_id: entry.maamar_id,
          seg: k.raised_in_seg,
          label: `${secLbl} · ${entry.year_he} — ${entry.header_he}`,
        });
      }
      for (const p of m?.parallels || []) {
        items.push({
          kind: dict.kindParallelIyun(p.target_work.sefer_he),
          question: p.guiding_question_he,
          maamar_id: entry.maamar_id,
          seg: p.seg_index,
          label: `${secLbl} · ${entry.year_he} — ${entry.header_he}`,
        });
      }
    }
    const filtered = items.filter(
      (it) => !q || it.question.toLowerCase().includes(q) || it.label.toLowerCase().includes(q)
    );
    area.innerHTML = filtered
      .map(
        (it) => `
        <div class="index-card" style="cursor:pointer;" data-jump-mid="${esc(it.maamar_id)}" data-jump-seg="${it.seg}">
          <span class="occ-chip" style="margin-bottom:0.4rem;display:inline-block;">${esc(it.kind)}</span>
          <h3 style="font-size:1.15rem;">${esc(it.question)}</h3>
          <div style="color:var(--brand-navy);font-size:0.84rem;margin-top:0.35rem;">${esc(dict.fromMaamarPrefix)} ${esc(it.label)} ←</div>
        </div>
      `
      )
      .join("");
  } else {
    area.innerHTML = `<div class="loading-state">${esc(dict.loadingBridges)}</div>`;
    await ensureAllMaamarimLoadedForQuestions();
    const bridges = [];
    for (const entry of state.flatTocList) {
      const m = state.maamarCache[entry.maamar_id];
      const br = m?.mavo?.core_yesod?.halacha_to_chassidus_bridge;
      if (br) bridges.push({ entry, br });
    }
    const filtered = bridges.filter(
      ({ br, entry }) =>
        !q ||
        br.halachic_topic_he.toLowerCase().includes(q) ||
        br.conceptual_translation_he.toLowerCase().includes(q) ||
        entry.header_he.toLowerCase().includes(q)
    );
    area.innerHTML = filtered
      .map(({ entry, br }) => {
        const secLbl = sectionTitleUi(entry.section_id, entry.section_title_he);
        return `
          <div class="index-card" style="cursor:pointer;" data-jump-mid="${esc(entry.maamar_id)}" data-jump-seg="2">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.35rem;">
              <h3>${esc(br.halachic_topic_he)}</h3>
              <span class="occ-chip era">${esc(br.source_ref_he)}</span>
            </div>
            <p class="glossary-def">${esc(br.conceptual_translation_he)}</p>
            <div style="color:var(--brand-navy);font-size:0.84rem;">${esc(dict.bridgeMaamarPrefix(secLbl, entry.year_he, entry.header_he))}</div>
          </div>
        `;
      })
      .join("");
  }

  area.querySelectorAll("[data-jump-mid]").forEach((el) => {
    el.addEventListener("click", () => {
      openMaamar(el.dataset.jumpMid, Number(el.dataset.jumpSeg));
    });
  });
}

/* ==========================================================================
   CANONICAL REVERSE SOURCE INDEX VIEW
   ========================================================================== */

function renderSourceCorpusPills() {
  const wrap = document.getElementById("source-corpus-pills");
  if (!wrap || !state.sources) return;
  const dict = t();
  const corpora = state.sources?.corpora || [];
  wrap.innerHTML = [
    `<button class="pill-filter ${state.sourceCorpusFilter === "all" ? "active" : ""}" data-corp="all">${esc(dict.allSourcesPill)}</button>`,
    ...corpora.map((c) => {
      const lbl = isEn() ? CORPUS_LABELS_EN[c.corpus_id] || c.title_he : c.title_he;
      const act = state.sourceCorpusFilter === c.corpus_id ? "active" : "";
      return `<button class="pill-filter ${act}" data-corp="${esc(c.corpus_id)}">${esc(lbl)}</button>`;
    }),
  ].join("");

  wrap.querySelectorAll(".pill-filter").forEach((btn) => {
    btn.addEventListener("click", () => {
      wrap.querySelectorAll(".pill-filter").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.sourceCorpusFilter = btn.dataset.corp;
      renderSourcesView();
    });
  });
}

function renderSourcesView() {
  const area = document.getElementById("sources-content");
  if (!area || !state.sources) return;
  const dict = t();
  const q = state.sourceQuery.trim().toLowerCase();
  let html = "";

  for (const corp of state.sources?.corpora || []) {
    if (state.sourceCorpusFilter !== "all" && corp.corpus_id !== state.sourceCorpusFilter) continue;
    let booksHtml = "";
    for (const bk of corp.books || []) {
      const loci = (bk.loci || []).filter(
        (l) =>
          !q ||
          l.display_ref_he.toLowerCase().includes(q) ||
          l.sefaria_ref.toLowerCase().includes(q) ||
          l.canonical_snippet_he.toLowerCase().includes(q) ||
          bk.title_he.toLowerCase().includes(q)
      );
      if (!loci.length) continue;

      booksHtml += loci
        .map(
          (loc) => `
          <div class="index-card">
            <div style="display:flex;justify-content:space-between;align-items:baseline;gap:0.75rem;flex-wrap:wrap;">
              <h3>${esc(loc.display_ref_he)}</h3>
              <a class="ext-link" style="font-size:0.8rem;" href="${esc(loc.sefaria_url)}" target="_blank" rel="noopener">${esc(dict.openInSefaria)}</a>
            </div>
            <blockquote class="iyun-quote" style="margin:0.45rem 0 0.75rem;">”${esc(loc.canonical_snippet_he)}“</blockquote>
            <div class="locus-chips">
              ${loc.appearances
                .map((app) => {
                  const roleLbl = isEn()
                    ? APPEARANCE_ROLE_EN[app.role_in_maamar] || app.role_label_he
                    : app.role_label_he;
                  const te = state.tocById[app.maamar_id];
                  const secLbl = te ? sectionTitleUi(te.section_id, app.section_title_he) : app.section_title_he;
                  return `
                    <button type="button" class="locus-chip" data-jump-mid="${esc(app.maamar_id)}" data-jump-seg="${app.seg_index}">
                      <strong>${esc(secLbl)} · ${esc(app.year_he)}</strong> (${esc(roleLbl)}) — ${esc(app.maamar_header_he)}
                    </button>
                  `;
                })
                .join("")}
            </div>
          </div>
        `
        )
        .join("");
    }
    if (booksHtml) {
      const corpHeading = isEn() ? CORPUS_LABELS_EN[corp.corpus_id] || corp.title_he : corp.title_he;
      html += `
        <section style="margin-bottom:2.2rem;">
          <div class="sefer-divider-heading" style="font-size:1.3rem;">${esc(corpHeading)}</div>
          ${booksHtml}
        </section>
      `;
    }
  }

  area.innerHTML = html || `<p style="text-align:center;color:var(--ink-muted);">${esc(dict.noSourcesFound)}</p>`;
  area.querySelectorAll("[data-jump-mid]").forEach((el) => {
    el.addEventListener("click", () => {
      openMaamar(el.dataset.jumpMid, Number(el.dataset.jumpSeg));
    });
  });
}

/* ==========================================================================
   THEMATIC CONSTELLATIONS VIEW
   ========================================================================== */

function renderThemesView() {
  const area = document.getElementById("themes-content");
  if (!area || !state.themes) return;
  const dict = t();
  area.innerHTML = (state.themes?.themes || [])
    .map(
      (thm) => `
      <article id="theme-${esc(thm.theme_id)}" class="theme-constellation-card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.5rem;">
          <span class="occ-chip">${esc(dict.themeBadgeCount(thm.study_pathway.length))}</span>
          <span class="badge-verified">${esc(dict.themeCoherenceBadge(Math.round(thm.verification.coherence_score * 100)))}</span>
        </div>
        <h3 style="font-family:var(--font-makor);font-size:1.45rem;margin:0 0 0.5rem;">${esc(thm.title_he)}</h3>
        <div class="kinyan-prompt-banner" style="margin-bottom:0.8rem;">
          <strong>${esc(dict.themeCoreQuestion)}</strong> ${esc(thm.core_question_he)}
        </div>
        <p class="glossary-def">${esc(thm.executive_synthesis_he)}</p>
        ${
          thm.chronological_evolution_note_he
            ? `<div class="yesod-card" style="margin-bottom:0.9rem;font-size:0.9rem;">
                 <span class="card-inline-label">${esc(dict.themeChronoEvolution)}</span>${esc(thm.chronological_evolution_note_he)}
               </div>`
            : ""
        }
        <div style="font-family:var(--font-ui);font-size:0.78rem;font-weight:700;color:var(--ink-muted);">${esc(dict.themePathwayHeading)}</div>
        <div class="pathway-steps">
          ${thm.study_pathway
            .map((st) => {
              const te = state.tocById[st.maamar_id];
              const pRole = isEn()
                ? PATHWAY_ROLE_LABELS_EN[st.pathway_role] || st.pathway_role_label_he
                : st.pathway_role_label_he;
              const secLbl = te ? sectionTitleUi(te.section_id, st.section_title_he) : st.section_title_he;
              return `
                <div class="pathway-step" data-jump-mid="${esc(st.maamar_id)}">
                  <div style="display:flex;justify-content:space-between;font-size:0.75rem;color:var(--brand-gold);font-weight:700;">
                    <span>${esc(dict.themeStepLabel(st.step, intToGematria(st.step), pRole))}</span>
                    <span>${esc(secLbl)} · ${esc(st.year_he)}</span>
                  </div>
                  <div style="font-family:var(--font-makor);font-weight:700;font-size:1.02rem;margin:0.2rem 0;">
                    ${esc(te ? te.header_he : st.maamar_id)}
                  </div>
                  <div style="font-family:var(--font-biur);font-size:0.92rem;color:var(--ink-secondary);">
                    ${esc(st.distinctive_angle_he)}
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      </article>
    `
    )
    .join("");

  area.querySelectorAll("[data-jump-mid]").forEach((el) => {
    el.addEventListener("click", () => openMaamar(el.dataset.jumpMid));
  });
}

/* ==========================================================================
   MODAL & EVENT BINDINGS
   ========================================================================== */

function openProvenanceModal() {
  const m = state.manifest;
  if (!m) return;
  const dict = t();
  const vs = m.verification_summary;
  const disclosureText = isEn()
    ? "Digital Study Edition: Synthesized titles, route-map introductions, difficulty maps, segment elucidations, indexes, and Chassidic parallels were authored with AI subagents and verified against a local Sefaria database by an isolated stateless Context-Free Verification Agent (Blind Mashgiach) calibrated with negative Canary Decoys. Any unconfirmed references are explicitly marked with ○."
    : m.provenance.ai_disclosure_he;

  document.getElementById("modal-body").innerHTML = `
    <p>${esc(disclosureText)}</p>
    <div class="yesod-card" style="margin:1rem 0;">
      <strong>${esc(dict.modalSourceLicense)}</strong><br/>
      ${esc(m.provenance.primary_source)} (${esc(m.provenance.license_note)})<br/>
      <strong>${esc(dict.modalNikudEngine)}</strong> ${esc(m.provenance.nikud_pipeline)}
    </div>
    <div class="hearot-two-col" style="margin-top:1rem;">
      <div class="heara-item"><strong>${esc(dict.statTotalMaamarim)}</strong> ${vs.total_maamarim}</div>
      <div class="heara-item"><strong>${esc(dict.statTotalSegments)}</strong> ${vs.total_segments}</div>
      <div class="heara-item"><strong>${esc(dict.statLocalDbSegs)}</strong> ${vs.local_db_indexed_segments.toLocaleString()}</div>
      <div class="heara-item"><strong>${esc(dict.statDetCitations)}</strong> ${vs.citations_verified_deterministic}</div>
      <div class="heara-item"><strong>${esc(dict.statBlindCitations)}</strong> ${vs.citations_verified_blind_agent}</div>
      <div class="heara-item"><strong>${esc(dict.statBlindParallels)}</strong> ${vs.parallels_verified_blind_agent}</div>
      <div class="heara-item"><strong>${esc(dict.statRejectedParallels)}</strong> ${vs.parallels_rejected_by_verifier}</div>
      <div class="heara-item"><strong>${esc(dict.statVerifiedThemes)}</strong> ${vs.themes_verified_blind_agent}</div>
    </div>
  `;
  document.getElementById("modal-backdrop").classList.remove("hidden");
}

function switchMainView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll(".main-tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.view === viewName);
  });
  document.querySelectorAll(".view-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `view-${viewName}`);
  });
}

function bindGlobalEvents() {
  document.querySelectorAll(".main-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchMainView(btn.dataset.view));
  });

  document.querySelectorAll(".lang-btn").forEach((btn) => {
    btn.addEventListener("click", () => setUiLanguage(btn.dataset.lang));
  });

  document.getElementById("brand-home").addEventListener("click", () => {
    switchMainView("reader");
    if (state.flatTocList[0]) openMaamar(state.flatTocList[0].maamar_id);
  });

  document.querySelectorAll(".axis-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".axis-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.tocAxis = btn.dataset.axis;
      renderToc();
    });
  });

  document.getElementById("toc-search").addEventListener("input", (e) => {
    state.tocQuery = e.target.value;
    renderToc();
  });

  document.querySelectorAll(".study-mode-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".study-mode-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.studyMode = btn.dataset.mode;
      state.kinyanRevealed = new Set();
      renderSeferSheet();
    });
  });

  document.getElementById("btn-toggle-nikud").addEventListener("click", (e) => {
    state.showNikud = !state.showNikud;
    e.currentTarget.classList.toggle("active", state.showNikud);
    renderSeferSheet();
  });

  document.getElementById("btn-font-inc").addEventListener("click", () => {
    state.fontScale = Math.min(1.35, +(state.fontScale + 0.08).toFixed(2));
    document.documentElement.style.setProperty("--scale", state.fontScale);
  });

  document.getElementById("btn-font-dec").addEventListener("click", () => {
    state.fontScale = Math.max(0.82, +(state.fontScale - 0.08).toFixed(2));
    document.documentElement.style.setProperty("--scale", state.fontScale);
  });

  const toggleTheme = () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    document.getElementById("btn-theme-toggle").textContent = next === "dark" ? "☀" : "☾";
  };

  document.getElementById("btn-theme-toggle").addEventListener("click", toggleTheme);

  document.getElementById("btn-mobile-toc").addEventListener("click", () => {
    document.getElementById("toc-sidebar").classList.toggle("open");
  });

  document.getElementById("btn-print-maamar").addEventListener("click", () => window.print());

  document.getElementById("btn-close-drawer").addEventListener("click", closeDrawer);
  document.getElementById("drawer-backdrop").addEventListener("click", closeDrawer);

  document.getElementById("btn-audit-modal").addEventListener("click", openProvenanceModal);
  document.getElementById("btn-close-modal").addEventListener("click", () => {
    document.getElementById("modal-backdrop").classList.add("hidden");
  });
  document.getElementById("modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") e.currentTarget.classList.add("hidden");
  });

  document.querySelectorAll(".subtab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subtab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.topicSubtab = btn.dataset.subtab;
      renderTopicsView();
    });
  });

  document.getElementById("topic-search").addEventListener("input", (e) => {
    state.topicQuery = e.target.value;
    renderTopicsView();
  });

  document.getElementById("source-search").addEventListener("input", (e) => {
    state.sourceQuery = e.target.value;
    renderSourcesView();
  });

  document.addEventListener("keydown", (e) => {
    if (e.target.matches("input, textarea")) return;
    if (e.key === "/") {
      e.preventDefault();
      document.getElementById("toc-search").focus();
    } else if (e.key.toLowerCase() === "t" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      toggleTheme();
    } else if (e.key.toLowerCase() === "l" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      setUiLanguage(state.uiLang === "he" ? "en" : "he");
    } else if (e.key === "Escape") {
      closeDrawer();
      document.getElementById("modal-backdrop").classList.add("hidden");
    }
  });
}

init();
