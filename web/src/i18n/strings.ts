/**
 * Complete Hebrew / English UI dictionaries and taxonomy/label formatters
 * for the Shem MiShmuel React UI.
 */

import lexicon from "../../matching-lexicon.json" with { type: "json" };
import {
  formatHebrewYearDisplay,
  formatNumericHebrewYear,
  formatOccasionLabel,
  formatRefUi,
  intToGematria,
} from "../../ui-helpers.ts";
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
  readonly brandSubShort: string;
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
  readonly githubLinkTitle: string;
  readonly trustDefault: string;
  readonly trustSummary: (m: number, links: number) => string;
  readonly trustCompact: (m: number, links: number) => string;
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
  readonly remezDrawerLabel: string;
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
  readonly quotedInWitnessesLabel: string;
  readonly expoundingSourcesLabel: (n: number) => string;
  readonly expounderPrimaryBadge: string;
  readonly expounderParallelBadge: string;
  readonly sameAngleGroupLabel: string;
  readonly otherAnglesGroupLabel: string;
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
  readonly subtabExpounders: string;
  readonly expoundersGraphHeading: string;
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
  readonly slipCitesLabel: string;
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
  readonly themeStartPathwayBtn: string;
  readonly themeStepLabel: (stepNum: number, stepG: string, roleLbl: string) => string;
  readonly themeContrastiveLead: string;
  readonly themeExemplarsLead: string;
  readonly graphPredicateFilterAll: string;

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
  readonly slipTabWitnesses: (n: number) => string;
  readonly slipTabExpounders: (n: number) => string;
  readonly slipTabParallels: (n: number) => string;
  readonly slipTabInSefer: (n: number) => string;
  readonly slipTabVerification: string;
  readonly slipTabSearch: string;
  readonly slipTabBiur: string;
  readonly slipTabContext: string;
  readonly slipShowMore: string;
  readonly slipShowLess: string;
  readonly slipVerifiedDeterministic: (pct: number) => string;
  readonly slipVerifiedBlind: string;
  readonly slipUnconfirmedNote: string;
  readonly slipUnavailableNote: string;
  readonly slipFullAuditLink: string;
  readonly slipPrevOverlap: string;
  readonly slipNextOverlap: string;
  readonly slipPrevBtn: string;
  readonly slipNextBtn: string;
  readonly slipCitCounter: (cur: number, total: number) => string;
  readonly slipOverlapLabel: (cur: number, total: number) => string;
  readonly slipOpenSefariaShort: string;
  readonly slipOpenSourceShort: (prov: string) => string;
  readonly slipShowSnippet: string;
  readonly slipLoadingSnippet: string;
  readonly slipNoSnippet: string;
  readonly slipCloseNestedLabel: string;
  readonly slipStackContextLabel: (count: number) => string;
  readonly slipResizeHandleLabel: string;
  readonly prefsLanguageLabel: string;
  readonly prefsTextLabel: string;
  readonly prefsScaleLabel: string;

  // Phase 0 & Phase 1 Learning Experience Upgrades
  readonly readingLensAria: string;
  readonly lens0Label: string;
  readonly lens0Title: string;
  readonly lens1Label: string;
  readonly lens1Title: string;
  readonly lens2Label: string;
  readonly lens2Title: string;
  readonly lens3Label: string;
  readonly lens3Title: string;
  readonly lens4Label: string;
  readonly lens4Title: string;
  readonly prefsInlineSubheadings: string;
  readonly prefsPivotBold: string;
  readonly wordLookupBtn: string;
  readonly wordLookupBtnTitle: string;
  readonly wordLookupDialogTitle: (word: string) => string;
  readonly wordLookupTabCorpus: (n: number) => string;
  readonly wordLookupTabLexicon: string;
  readonly wordLookupInCurrentMaamar: string;
  readonly wordLookupInCorpus: string;
  readonly wordLookupNoCorpusHits: string;
  readonly wordLookupLoadingLexicon: string;
  readonly wordLookupOfflineHint: string;
  readonly wordLookupNoLexiconHits: string;
  readonly compassBtn: string;
  readonly compassBtnTitle: string;
  readonly compassHeading: string;
  readonly compassQuadTop: string;
  readonly compassQuadRight: string;
  readonly compassQuadLeft: string;
  readonly compassQuadBottom: string;
  readonly compassEmptyQuad: string;
  readonly compassStartTrail: string;
  readonly compassBackBtn: string;
  readonly compassJumpCenterHint: string;
  readonly compassPopupOpenInSefaria: string;
  readonly compassPopupOpenFullFootnote: string;
  readonly compassPopupOpenFullSource: string;
  readonly compassPopupCenterInCompass: string;
  readonly compassPopupJumpToSeg: (segLabel: string) => string;
  readonly compassPopupSearchSources: string;
  readonly compassPopupConnectedDiscourses: string;
  readonly compassPopupRelatedConcepts: string;
  readonly compassPopupSharedBridges: string;
  readonly compassPopupLoadingTarget: string;
  readonly compassPopupUnavailableNote: string;
  readonly compassPopupSearchExternal: string;
  readonly compassPopupNoFragment: string;
  readonly compassPopupCurrentCenter: string;
  readonly compassPopupGraphDegree: (count: number) => string;
  readonly compassPopupEdgeLabel: (edgeKind: string) => string;
  readonly graphNodeBreadcrumbAria: string;
  readonly graphNodeBackToMaamar: string;
  readonly graphNodeBrowseIndex: string;
  readonly graphNodeLoading: string;
  readonly graphNodeConnectionsCount: (count: number) => string;
  readonly graphNodeAliasesLabel: string;
  readonly graphNodeSummaryHeading: string;
  readonly graphNodePrimarySourceHeading: string;
  readonly graphNodeDiscoursesHeading: string;
  readonly graphNodeNoDiscourses: string;
  readonly graphNodeRelatedHeading: string;
  readonly graphNodeNoRelated: string;
  readonly graphNodeSourcesHeading: string;
  readonly graphNodeNoSources: string;
  readonly graphNodeDirectSource: string;
  readonly graphNodeSharedSource: string;
  readonly graphNodeSearchInSources: string;
  readonly graphNodeOpenInGraph: string;
  readonly graphNodeConstellationAria: string;
  readonly graphNodeViewGraph: string;
  readonly graphNodeViewList: string;
  readonly graphNodeOverflowLabel: (count: number) => string;
  readonly graphNodeConnectedVia: (titleHe: string) => string;
  readonly graphNodeAllKinds: string;
  readonly graphNodeLoadingSourceSnippet: string;
  readonly expoundersOpenAngleInGraph: string;
  readonly expoundersViewSnippetAria: string;
  readonly graphNodeKindTopic: string;
  readonly graphNodeKindKushya: string;
  readonly graphNodeKindMashal: string;
  readonly graphNodeKindHalacha: string;
  readonly graphNodeKindMotif: string;
  readonly graphNodeKindAngle: string;
  readonly graphNodeKindSource: string;
  readonly graphNodeKindWork: string;
  readonly graphNodeKindAuthor: string;
  readonly graphNodeKindCourt: string;
  readonly graphNodeKindMaamar: string;
  readonly blueprintToggleBtn: string;
  readonly blueprintAria: string;
  readonly blueprintStageOpening: string;
  readonly blueprintStageKushya: string;
  readonly blueprintStageMashal: string;
  readonly blueprintStageYesod: string;
  readonly blueprintStageTirutz: string;
  readonly blueprintStageAvodah: string;
  readonly blueprintVeiledLabel: string;
  readonly blueprintSpineSkimBtn: string;
  readonly blueprintSpineSkimTitle: string;
  readonly blueprintPrevMove: string;
  readonly blueprintNextMove: string;
  readonly blueprintOffscreenPreviewLabel: string;
  readonly tocTimeBucket: (bucket: string) => string;
  readonly biurimBandHeading: string;
  readonly tziyunimBandHeading: string;
  readonly seeEarlierNoteLink: (noteNum: number) => string;
  readonly diyukDiffToggleBtn: string;
  readonly diyukDiffHeading: string;
  readonly diyukDiffSmSide: string;
  readonly diyukDiffSourceSide: string;
  readonly diyukDiffLegendShared: string;
  readonly diyukDiffLegendAdded: string;
  readonly diyukDiffLegendOmitted: string;
  readonly pinToStudyDeskBtn: string;
  readonly pinInlinePopinBtn: string;
  readonly unpinPopinBtn: string;
  readonly studyDeskAria: string;
  readonly collapsePaneBtn: string;
  readonly expandPaneBtn: string;
  readonly backlinksHeading: (n: number) => string;
  readonly backlinksSubtitle: string;
  readonly shareLayerBtn: string;
  readonly shareLayerBtnTitle: string;
  readonly shareLayerCopiedToast: string;
  readonly shareLayerEmptyToast: string;
  readonly sharedLayerBannerLead: (n: number) => string;
  readonly sharedLayerImportBtn: string;
  readonly sharedLayerDismissBtn: string;
  readonly sharedLayerImportedToast: (n: number) => string;
  readonly subtabGraphExplorer: string;
  readonly graphExplorerHeading: string;
  readonly graphModeScite: string;
  readonly graphModeGenealogy: string;
  readonly graphModeBridge: string;
  readonly graphBridgeFromLabel: string;
  readonly graphBridgeToLabel: string;
  readonly graphBridgeFindBtn: string;
  readonly graphBridgeNoPath: string;
  readonly graphStartTrailBtn: string;
  readonly graphTrailBarLabel: (title: string, cur: number, total: number) => string;
  readonly graphTrailPrev: string;
  readonly graphTrailNext: string;
  readonly graphTrailExit: string;
  readonly printPresetHeading: string;
  readonly printPreset1m: string;
  readonly printPreset5m: string;
  readonly printPreset30m: string;
  readonly printOptDualBand: string;
  readonly printOptQrCode: string;
  readonly printQrCaption: string;

  // Phase 2: Cross-Year River & Matrix, Liturgy, Expounders 2.0, Girsa Badges, Correspondences & Implicit Allusions
  readonly subtabRiver: string;
  readonly riverHeading: string;
  readonly riverSubtitle: string;
  readonly riverShowFullDetailsBtn: string;
  readonly riverHideFullDetailsBtn: string;
  readonly riverBridgesOnlyBtn: string;
  readonly topicsCollapseAllBtn: string;
  readonly topicsExpandAllBtn: string;
  readonly topicsFilterAll: string;
  readonly topicsClearFiltersBtn: string;
  readonly topicsFilterByCategoryAria: string;
  readonly topicsGroupByLabel: string;
  readonly topicsSortLabel: string;
  readonly topicsSortDefault: string;
  readonly topicsSortCount: string;
  readonly topicsSortAlpha: string;
  readonly topicsSortChrono: string;
  readonly topicsDensityLabel: string;
  readonly topicsDensityDetailed: string;
  readonly topicsDensityCompact: string;
  readonly topicsJumpToAria: string;
  readonly topicsCrossTabMatchesLead: string;
  readonly avodahSubFacetLabels: Readonly<Record<string, string>>;
  readonly primerDifficultyLabels: Readonly<Record<string, string>>;
  readonly halachaWorkFamilyLabels: Readonly<Record<string, string>>;
  readonly topicsGroupLabels: Readonly<Record<string, string>>;
  readonly topicsFrequencyLabels: Readonly<Record<string, string>>;
  readonly topicsPrimerFreqLabels: Readonly<Record<string, string>>;
  readonly topicsIdfRarityLabels: Readonly<Record<string, string>>;
  readonly topicsEraCoverageLabels: Readonly<Record<string, string>>;
  readonly topicsYearCountLabels: Readonly<Record<string, string>>;
  readonly topicsMultiAngleLabels: Readonly<Record<string, string>>;
  readonly topicsWitnessCountLabels: Readonly<Record<string, string>>;
  readonly topicsExpounderTierLabels: Readonly<Record<string, string>>;
  readonly topicsHopCountLabels: Readonly<Record<string, string>>;
  readonly topicsMultiIntentLabels: Readonly<Record<string, string>>;
  readonly topicsShowAllInGroup: (n: number) => string;
  readonly topicsShowLessInGroup: string;
  readonly questionsFilterRecurring: string;
  readonly questionsFilterKushya: string;
  readonly questionsFilterParallel: string;
  readonly bridgesFilterRarePairs: string;
  readonly bridgesFilterAllStreams: string;
  readonly mashalFamilyLabels: Readonly<Record<string, string>>;
  readonly motifCueFamilyLabels: Readonly<Record<string, string>>;
  readonly riverBasisLabels: Readonly<Record<string, string>>;
  readonly riverFilterGroupsAria: string;
  readonly riverBasisCalendarBridge: string;
  readonly riverBasisKushyaTarget: string;
  readonly riverBasisOpeningAnchor: string;
  readonly dynastyFilterCourtAria: string;
  readonly dynastyNoMatches: string;
  readonly sciteFilterByTierAria: string;
  readonly genealogyFilterByTierAria: string;
  readonly bridgeRouteSectionHeading: (idx: number, cost: string) => string;
  readonly conceptsIndexHeading: string;
  readonly pillarConcepts: string;
  readonly pillarQuestions: string;
  readonly pillarBridges: string;
  readonly pillarLineage: string;
  readonly pillarExplore: string;
  readonly biureiMusagimHeading: string;
  readonly dynasticLineageHeading: string;
  readonly subtabPrimers: string;
  readonly subtabDynasty: string;
  readonly topicsPillarsNavAria: string;
  readonly topicsChildTabsNavAria: string;
  readonly riverCalendarBridgeTag: string;
  readonly riverYearsUnit: string;
  readonly riverEraSochatchov: string;
  readonly riverEraLodz: string;
  readonly riverEraOtwock: string;
  readonly riverLegendSelfRef: string;
  readonly riverLegendEvolution: string;
  readonly riverSvgAria: (title: string) => string;
  readonly riverLoadingHint: string;
  readonly riverEmptyHint: string;
  readonly matrixFacetCatalyst: string;
  readonly matrixFacetKushya: string;
  readonly matrixFacetYesod: string;
  readonly matrixFacetAvodah: string;
  readonly matrixFacetCitations: string;
  readonly matrixSharedCitations: string;
  readonly matrixUniqueCitations: string;
  readonly matrixMobileYearTabsAria: string;
  readonly moreYearsOnSourceBadge: (n: number) => string;
  readonly moreYearsOnSourceTitle: string;
  readonly liturgyCategoryHe: string;
  readonly liturgyCategoryEn: string;
  readonly stanceAgrees: string;
  readonly stanceExpands: string;
  readonly stanceDisagrees: string;
  readonly stanceParallel: string;
  readonly supercommentaryOnPrefix: (base: string) => string;
  readonly disputationToggleBtn: string;
  readonly disputationListBtn: string;
  readonly disputationViewTitle: string;
  readonly disputationSmHeading: string;
  readonly disputationContrastHeading: string;
  readonly disputedPhrasePrefix: string;
  readonly girsaKindIntentional: string;
  readonly girsaKindAlternative: string;
  readonly girsaKindMemory: string;
  readonly girsaKindExact: string;
  readonly girsaProvBlind: string;
  readonly girsaProvHeuristic: string;
  readonly corrSectionAria: string;
  readonly corrKindHalacha: string;
  readonly corrKindMashal: string;
  readonly corrHalachaColumn: string;
  readonly corrChassidusColumn: string;
  readonly corrMashalColumn: string;
  readonly corrNimshalColumn: string;
  readonly corrProvenanceVerified: string;
  readonly corrProvenanceStructural: string;
  readonly corrClickHint: string;
  readonly implicitAllusionBadge: string;
  readonly sciteFilterAll: string;
  readonly sciteFilterLiturgyOnly: string;
}

export const UI_STRINGS: Readonly<Record<UiLang, UiStrings>> = {
  he: {
    pageTitle: "שם משמואל — מהדורת עיון אינטראקטיבית",
    brandEmblem: "ש״מ",
    brandMain: "שם משמואל",
    brandSub: "רבי שמואל בורנשטיין מסוכטשוב · מהדורת עיון מנוקדת ומקושרת",
    brandSubShort: "סוכטשוב · מהדורת עיון",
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
    githubLinkTitle: "קוד המקור ב-GitHub",
    trustDefault: "אימות עיוור פעיל",
    trustSummary: (m, links) =>
      `${m.toLocaleString("en-US")} מאמרים · ${links.toLocaleString("en-US")} קישורים מאומתים`,
    trustCompact: (_m, links) => `${links.toLocaleString("en-US")} מאומתים`,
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
    themeBtnTitle: "החלף ערכת צבעים (T)",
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
    modeElucidatedTitle:
      "מקור מנוקד עם כותרות צד לכל פסקה וביאור מונחים נקודתי",
    modePure: "מקור בלבד",
    modePureTitle:
      "צורת הדף הנקייה עם פתיחת ראשי תיבות וביאור מונחים במעבר עכבר",
    modeKinyan: "מצב קנין (יגיעה)",
    modeKinyanTitle:
      "מצב בית מדרש ליגיעה עצמית: חשיפה הדרגתית של הקושיות, היסוד והערות הצד",
    printBtn: "הדפס דף לימוד",
    printBtnTitle: "הדפס מאמר זה עם מקורותיו כדף חבורה",
    loadingCorpus: "טוען את מאגר שם משמואל...",
    loadingMaamarPrefix: "פותח מאמר:",
    loadError: (msg) => `שגיאה בטעינת הנתונים: ${msg}`,

    folioCenterTitle: "שם משמואל",
    folioSecYear: (secHe, yrHe) =>
      `${secHe} · שנת ${formatHebrewYearDisplay(yrHe)}`,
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
    remezDrawerLabel: "רמזים ומקבילות:",
    iyunFilterAll: "הכל",
    iyunCourtAll: "כל החצרות",
    oralTraditionBadge: "מסורת בע״פ",
    sefariaSegLink: "ספריא ↗",
    sefariaSegTitle: "פתח קטע זה בספריא",
    segPermalinkTitle: (segG) => `קישור ישיר לקטע ${segG}`,
    subSegPermalinkTitle: (segG, subIdx) =>
      `קישור ישיר לקטע ${segG} · ${String(subIdx)}`,

    hearotHeading: "הערות ומראי מקומות",
    badgeUnconfirmed: "טקסט אינו זמין",
    badgeUnconfirmedTitle:
      "טקסט המקור המלא אינו זמין כעת בספריא או במאגרים העבריים הפתוחים",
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
    blindReportBtn: (tot) => `דו״ח משגיח עיוור (${String(tot)}/10)`,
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
    unavailLeadsToggle: (n) =>
      `מועמדים חלקיים לבדיקה ידנית (${String(n)} הצעות לא מאומתות)`,
    unavailLeadsDisclaimer:
      "אלו תוצאות קרובות שלא עברו את סף ההתאמה הדטרמיניסטי — יש לאמת ידנית לפני אימוץ.",
    unavailSearchLabel: "קישורי חיפוש ישירים לאיתור המקור:",
    unavailOtherAppearances: (n) =>
      `מאמרים נוספים במהדורה זו המביאים מקור זה (${String(n)}):`,
    methodDeterministic: "התאמה מדויקת אוטומטית",
    methodBlindAgent: "אומת ע״י סוכן עיוור",
    quoteInSmLabel: (segG) => `לשון הציטוט בשם משמואל (אות ${segG}):`,
    girsaBannerPrefix: "הערת נוסח ודיוק:",
    openFullChapterSefaria: "פתח את הפרק המלא בספריא ↗",
    openSourceOnProvider: (prov) => `פתח את המקור ב-${prov} ↗`,
    openInProvider: (prov) => `פתח ב-${prov} ↗`,
    otherAppearancesLabel: (n) =>
      `מאמרים נוספים במהדורה זו המביאים מקור זה (${String(n)}):`,
    quotedInWitnessesLabel: "מובא ב:",
    expoundingSourcesLabel: (n) => `מפרשים בכיוון דומה (${String(n)}):`,
    expounderPrimaryBadge: "מפרש ישיר",
    expounderParallelBadge: "דרשה מקבילה",
    sameAngleGroupLabel: "באותו כיוון",
    otherAnglesGroupLabel: "כיוונים נוספים",
    auditReceiptHeader: (aid) => `קבלה מאת סוכן האימות חסר-ההקשר (${aid}):`,
    auditDetChecks: (pct) =>
      `בדיקת קיום במאגר ספריא מקומי: ✓ | חפיפת תווים: ${String(pct)}%`,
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
    selfRefAnchorExcerptLabel: (segG) =>
      `לשון ההפניה בשם משמואל (אות ${segG}):`,
    selfRefSummaryLabel: "סיכום המאמר שאליו מופנה הקישור:",
    selfRefTargetParagraphStepLabel: (segG) =>
      `תוכן הפסקה הרלוונטית (אות ${segG}):`,
    selfRefOpenHere: "פתח מאמר זה בשם משמואל ←",
    selfRefOpenParagraph: (segG) =>
      `עבור לפסקה הרלוונטית במאמר (אות ${segG}) ←`,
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
      "מיפוי שיטתי של יסודות המחשבה, לקסיקון מושגי סוכטשוב–קוצק–מהר״ל, ואינדקס השאלות, הגשרים והעיונים בספר",
    subtabConcepts: "מושגים ונושאים",
    subtabQuestions: "מפתח הקושיות והעיונים",
    subtabBridges: "גשר הלכה–חסידות (בית אבא)",
    subtabMeshalim: "מפתח המשלים",
    subtabLineage: "שלשלת המסירה",
    subtabExpounders: "מפת מפרשים וכיוונים",
    expoundersGraphHeading: "מפת מקורות, מפרשים וכיווני ביאור",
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
    slipCitesLabel: "מביא:",
    chainChildrenLabel: "מקורות פנימיים בקישור זה:",
    unavailableIntermediaryHint: "טקסט מקור ביניים זה אינו זמין",
    verbalDiyukBadge: (phrase) =>
      phrase ? `דיוק מילולי: ”${phrase}“` : "דיוק מילולי",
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
      "קבוצות מאמרים מפרשיות התורה והמועדים הסובבים על ציר רעיוני אחד, מסודרים כמסלול לימוד מדורג מהנחת היסוד ועד ההתפתחות לאורך השנים",
    themeBadgeCount: (n) => `חבורה נושאית · ${String(n)} מאמרים`,
    themeCoherenceBadge: (pct) => `לכידות מאומתת (${String(pct)}%)`,
    themeCoreQuestion: "שאלת היסוד המשותפת:",
    themeChronoEvolution: "התפתחות לאורך השנים:",
    themePathwayHeading: "מסלול לימוד מומלץ בחבורה:",
    themeStartPathwayBtn: "צא למסלול לימוד מודרך ←",
    themeStepLabel: (_stepNum, stepG, roleLbl) => `שלב ${stepG} · ${roleLbl}`,
    themeContrastiveLead: "קוטב הלכתי ורעיוני מקביל:",
    themeExemplarsLead: "מופעי יסוד בפרשיות ומועדים:",
    graphPredicateFilterAll: "כל סוגי הקשרים",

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
    focusBtn: "מיקוד",
    focusBtnTitle: "מצב מיקוד: הסתר תוכן עניינים (F)",
    shortcutsBtnTitle: "קיצורי מקלדת (?)",
    prevCitTitle: "מראה מקום קודם ([)",
    nextCitTitle: "מראה מקום הבא (])",
    dockDrawerTitle: "הצמד חלונית לצד הדף",
    themeSepiaShort: "ספיה",
    markLearned: "סמן כנלמד",
    learnedBadge: "נלמד",
    returnToLabel: "חזרה אל:",
    continueReadingLabel: "המשך לימוד:",
    kinyanRevealAll: "חשוף הכל",
    kinyanResetAll: "אפס",
    kinyanPinnedPrefix: "קושיה מרכזית:",
    copyWithCitBtn: "העתק עם מקור",
    highlightBtn: "הדגש",
    personalNoteBtn: "הערה",
    bookmarkBtn: "סימניה",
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
    searchLoadingCorpus: (done, total) =>
      `טוען מאמרים לחיפוש (${String(done)}/${String(total)})...`,
    searchNoResults: "לא נמצאו תוצאות מתאימות.",
    searchResultCount: (n) => `נמצאו ${String(n)} תוצאות`,
    printModalTitle: "אפשרויות הדפסת דף לימוד",
    printOptMavo: "כלול מבוא, קושיות ויסוד",
    printOptGlosses: "כלול כותרות צד וביאורי מונחים",
    printOptHearot: "כלול מראי מקומות (הערות)",
    printOptIyunim: "כלול עיונים והשוואות",
    printOptNotes: "כלול הערות אישיות",
    printOptTwoCol: "פריסה בשני טורים (צורת דף)",
    printDoBtn: "הדפס עכשיו",
    studyHubTitle: "הלימוד שלי — סימניות, הערות ומעקב",
    studyTabBookmarks: "סימניות",
    studyTabNotes: "הערות אישיות",
    studyTabLearned: "מעקב לימוד",
    studyTabBackup: "גיבוי ואופליין",
    exportJsonBtn: "ייצוא JSON",
    importJsonBtn: "ייבוא JSON",
    cacheOfflineBtn: "הורד את כל הספר לקריאה אופליין",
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
    reportMistakeSegBtn: "דווח שגיאה בקטע",
    reportMistakeSelBtn: "דווח שגיאה",
    reportMistakeItemBtn: "דווח על שגיאה",
    mistakeLocationLabel: "מיקום והקשר",
    mistakeCategoryLabel: "קטגוריית השגיאה",
    mistakeSelectedTextLabel: "טקסט מסומן / ציטוט (אופציונלי)",
    mistakeSelectedTextPlaceholder: "הדבק או הקלד את המילה או הביטוי השגוי...",
    mistakeContextLabel: "הסבר / הקשר נוסף (אופציונלי)",
    mistakeContextPlaceholder:
      "תאר בקצרה מה שגוי ומה אמור להיות במקום (אופציונלי)...",
    mistakeSubmitBtn: "שמור לרשימה",
    mistakeUpdateBtn: "עדכן דיווח",
    mistakeCopyPromptBtn: (n) => `העתק לפרומפט (${String(n)})`,
    mistakeCopyJsonBtn: "{ } העתק JSON",
    mistakeExportJsonBtn: "הורד JSON",
    mistakeImportJsonBtn: "ייבוא JSON",
    mistakeClearAllBtn: "נקה הכל",
    mistakeClearConfirmPrompt: (n) =>
      `למחוק את כל ${String(n)} הדיווחים השמורים?`,
    mistakeClearConfirmBtn: "אשר מחיקה",
    mistakeFilterAll: "הכל",
    mistakeEditBtn: "ערוך",
    mistakeEmptyState:
      "אין עדיין שגיאות שמורות. ניתן לדווח מתוך כל קטע, בסימון טקסט, בחלונית מקור/עיון, בבועת ר״ת/ביאור מוצמדת או בקיצור R.",
    mistakeSavedToast: (n) => `הדיווח נשמר (סה״כ ${String(n)})`,
    mistakeUpdatedToast: "הדיווח עודכן",
    mistakeDeletedToast: "הדיווח הוסר",
    mistakeClearedToast: "רשימת השגיאות נוקתה",
    mistakeCopiedPromptToast: (n) =>
      `הועתקו ${String(n)} דיווחים בפורמט פרומפט ללוח`,
    mistakeCopiedJsonToast: "הועתק JSON של הדיווחים ללוח",
    mistakeImportedToast: (n) => `יובאו ${String(n)} דיווחים`,
    mistakeCopyErrorToast: "לא ניתן להעתיק ללוח",
    slipTabWitnesses: (n) => `עדים (${String(n)})`,
    slipTabExpounders: (n) => `מפרשים (${String(n)})`,
    slipTabParallels: (n) => `מקבילות (${String(n)})`,
    slipTabInSefer: (n) => `בשם משמואל (${String(n)})`,
    slipTabVerification: "אימות",
    slipTabSearch: "חיפוש",
    slipTabBiur: "ביאור",
    slipTabContext: "הקשר ואימות",
    slipShowMore: "המשך",
    slipShowLess: "פחות",
    slipVerifiedDeterministic: (pct) =>
      `אומת בהשוואה מילולית (${String(pct)}% חפיפה)`,
    slipVerifiedBlind: "אומת ע״י בודק עיוור",
    slipUnconfirmedNote: "מקור זה טרם אומת אוטומטית באופן מלא.",
    slipUnavailableNote: "טקסט המקור אינו זמין במהדורה דיגיטלית.",
    slipFullAuditLink: "דו״ח אימות מלא",
    slipPrevOverlap: "מובאה קודמת בטווח",
    slipNextOverlap: "מובאה הבאה בטווח",
    slipPrevBtn: "הקודם",
    slipNextBtn: "הבא",
    slipCitCounter: (cur, total) =>
      `מובאה ${String(cur)} מתוך ${String(total)}`,
    slipOverlapLabel: (cur, total) =>
      `מובאה ${String(cur)} מתוך ${String(total)} במילים אלו`,
    slipOpenSefariaShort: "ספריא",
    slipOpenSourceShort: (prov) => prov,
    slipShowSnippet: "הצג קטע מהמאמר",
    slipLoadingSnippet: "טוען קטע...",
    slipNoSnippet: "אין תצוגה מקדימה זמינה.",
    slipCloseNestedLabel: "חזור להערה הקודמת",
    slipStackContextLabel: (count) => `הקשר (${String(count)})`,
    slipResizeHandleLabel: "גרור לשינוי גודל החלונית (לחיצה כפולה לאיפוס)",
    prefsLanguageLabel: "שפת ממשק",
    prefsTextLabel: "טקסט המקור",
    prefsScaleLabel: "גודל גופן",

    readingLensAria: "עדשת קריאה וצפיפות ביאור",
    lens0Label: "דף נקי",
    lens0Title: "0: דף נקי — לשון המקור הטהורה ללא כותרות משנה ומראי מקומות",
    lens1Label: "ביאור",
    lens1Title: "1: ביאור — ניקוד, פיסוק, כותרות משנה וביאורי מונחים",
    lens2Label: "מקור וציון",
    lens2Title: "2: מקור וציון — בתוספת מבוא, ציוני מקורות ומראי מקומות",
    lens3Label: "בית מדרש",
    lens3Title:
      "3: בית מדרש — מהדורת העיון המלאה עם עיונים, מקבילות, מפרשים וקשרי המשך",
    lens4Label: "מדעי / ביקורתי",
    lens4Title:
      "4: מדעי / ביקורתי — בתוספת תיקוני דפוס [צ״ל] בגוף הטקסט והשוואת לשון ונוסח פתוחה",
    prefsInlineSubheadings: "כותרות משנה בין הפסקאות",
    prefsPivotBold: "הדגשת מילות ציר במהלך (להבין · אבל באמת · ובזה יובן)",
    wordLookupBtn: "מילון מילים",
    wordLookupBtnTitle:
      "חיפוש מילה בקונקורדנציית שם משמואל ובמילון ספריא (Alt+Click)",
    wordLookupDialogTitle: (word) => `עיון במילה: ${word}`,
    wordLookupTabCorpus: (n) => `בשם משמואל (${String(n)})`,
    wordLookupTabLexicon: "מילון ספריא (Jastrow / הערוך)",
    wordLookupInCurrentMaamar: "במאמר הנוכחי:",
    wordLookupInCorpus: "מופעים נוספים בספר שם משמואל:",
    wordLookupNoCorpusHits: "לא נמצאו מופעים נוספים במפתח הקונקורדנציה המקומי.",
    wordLookupLoadingLexicon: "פונה למילון ספריא (Jastrow / Klein / הערוך)...",
    wordLookupOfflineHint:
      "מילון ספריא החי אינו נגיש במצב אופליין — הקונקורדנציה הפנימית של שם משמואל זמינה במלואה.",
    wordLookupNoLexiconHits: "לא נמצאו הגדרות מילוניות בספריא לצורה זו.",
    compassBtn: "מצפן קשרים",
    compassBtnTitle: "מפת מצפן ב-4 כיוונים סביב המאמר הנוכחי",
    compassHeading:
      "מצפן הקשרים של המאמר (שורשים · בית אבא · התפתחות · מושגים)",
    compassQuadTop: "שורשים במקרא, בחז״ל ובזוה״ק",
    compassQuadRight: "קודמים, בית אבא ושנים מוקדמות",
    compassQuadLeft: "התפתחות בשנים מאוחרות ועבודת ה׳",
    compassQuadBottom: "מושגים משותפים, משלים וגשרי הלכה",
    compassEmptyQuad: "אין צמתים ישירים ברביע זה במאמר הנוכחי",
    compassStartTrail: "צא למסלול לימוד מודרך",
    compassBackBtn: "חזרה למאמר הקודם",
    compassJumpCenterHint: "המאמר המרכזי",
    compassPopupOpenInSefaria: "פתח מקור מלא בספריא",
    compassPopupOpenFullFootnote: "פתח הערה מלאה",
    compassPopupOpenFullSource: "פתח מאמר מלא",
    compassPopupCenterInCompass: "מרכז במצפן ועבור למאמר",
    compassPopupJumpToSeg: (segLabel) => `קפוץ ל${segLabel} במאמר`,
    compassPopupSearchSources: "כל המופעים באינדקס המקורות",
    compassPopupConnectedDiscourses: "מאמרים נוספים המקושרים בגרף",
    compassPopupRelatedConcepts: "מושגים וקשרים נוספים בגרף",
    compassPopupSharedBridges: "צמתים משותפים בין המאמרים",
    compassPopupLoadingTarget: "טוען קטע רלוונטי מן המאמר…",
    compassPopupUnavailableNote: "טקסט מקור מלא אינו זמין אוטומטית עבור מקור זה.",
    compassPopupSearchExternal: "חפש בספריא",
    compassPopupNoFragment: "אין קטע מקור ישיר שמור — ניתן לפתוח את המקור המלא או לעיין במאמרים המקושרים.",
    compassPopupCurrentCenter: "מאמר נוכחי",
    compassPopupGraphDegree: (count) => `${String(count)} מאמרים בגרף`,
    compassPopupEdgeLabel: (edgeKind) => {
      const m: Readonly<Record<string, string>> = {
        quotes_verbatim_corroboration: "סיוע והבאת לשון",
        extracts_verbal_diyuk: "דיוק בלשון",
        targets_with_kushya: "מוקד קושיא",
        resolves_contradiction_with: "יישוב סתירה",
        echoes_without_naming: "הרמזה סמויה",
        transmits_via_intermediary: "מסירה מתווכת",
        qualifies_scope: "מסייג ומגדיר",
        reinterprets_baal_drush: "דרוש חסידי מחודש",
        reinterprets_or_supports: "דרוש וביסוס",
        parallel_iyun: "הקבלה לעיון",
        parallel_ayen_od: "עיין עוד",
        self_ref: "הפניה עצמית",
        cross_year_evolution: "התפתחות בין השנים",
        calendar_bridge: "גשר לוח השנה",
        work_lineage: "שושלת חיבורים",
        author_of: "מחבר",
        court_member: "בית חסידים",
        interprets_via_angle: "זווית פרשנית",
        angle_on_source: "עיונים במקור",
        expounds_angle: "פירוש לפי זווית",
        kushya_anchors_source: "מקור הקושיא",
        motif_witness: "עד למוטיב משותף",
        halacha_bridge: "גשר הלכה–חסידות",
        shares_topic: "מושג משותף",
        raises_kushya: "קושיא משותפת",
        uses_mashal: "משל משותף",
        shares_motif: "מוטיב משותף",
        resolves_tension: "יישוב קושיא וסתירה",
        builds_on_avnei_nezer: "מבוסס על אבני נזר",
        extends_maharal: "מרחיב יסוד המהר״ל",
        transfers_halachic_operator: "העתקת גדר הלכתי",
        reinterprets_pasuk_via: "הארת פסוק בחסידות",
        contrasts_with: "ניגוד הלכתי ורעיוני",
        co_develops: "פיתוח מקביל באותה שנה",
        evolves_into: "מתפתח למאמר מאוחר",
        verified: "קשר מאומת",
        inferred: "קשר משוער",
      };
      return m[edgeKind] ?? edgeKind.replace(/_/g, " ");
    },
    graphNodeBreadcrumbAria: "ניווט דף נושא בגרף",
    graphNodeBackToMaamar: "חזרה למאמר:",
    graphNodeBrowseIndex: "הצג באינדקס המלא",
    graphNodeLoading: "טוען קשרי גרף…",
    graphNodeConnectionsCount: (count) => `${String(count)} מאמרים מקושרים`,
    graphNodeAliasesLabel: "כינויים נוספים",
    graphNodeSummaryHeading: "תמצית וביאור",
    graphNodePrimarySourceHeading: "מקור יסודי בגרף",
    graphNodeDiscoursesHeading: "מאמרים מקושרים",
    graphNodeNoDiscourses: "לא נמצאו מאמרים מקושרים ישירות לצומת זה.",
    graphNodeRelatedHeading: "מושגים וקשרים קרובים בגרף",
    graphNodeNoRelated: "לא נמצאו צמתים קרובים נוספים.",
    graphNodeSourcesHeading: "מקורות קלאסיים וחיבורים",
    graphNodeNoSources: "לא נמצאו מקורות קלאסיים מקושרים.",
    graphNodeDirectSource: "מקור ישיר",
    graphNodeSharedSource: "משותף במאמרים",
    graphNodeSearchInSources: "חפש באינדקס המקורות",
    graphNodeOpenInGraph: "פתח בגרף הנושאים",
    graphNodeConstellationAria: "מפת קשרים ומושגים קרובים בגרף",
    graphNodeViewGraph: "מפה",
    graphNodeViewList: "רשימה",
    graphNodeOverflowLabel: (count) => `עוד ${String(count)} מושגים קרובים`,
    graphNodeConnectedVia: (titleHe) => `דרך המאמר: ${titleHe}`,
    graphNodeAllKinds: "הכל",
    graphNodeLoadingSourceSnippet: "טוען לשון המקור…",
    expoundersOpenAngleInGraph: "פתח זווית בגרף",
    expoundersViewSnippetAria: "הצג קטע מקור בחלונית",
    graphNodeKindTopic: "מושג משותף",
    graphNodeKindKushya: "קושיא",
    graphNodeKindMashal: "משל",
    graphNodeKindHalacha: "גשר הלכה",
    graphNodeKindMotif: "מוטיב משותף",
    graphNodeKindAngle: "זווית פרשנית",
    graphNodeKindSource: "מקור קלאסי",
    graphNodeKindWork: "חיבור / ספר",
    graphNodeKindAuthor: "מחבר",
    graphNodeKindCourt: "חצר חסידית",
    graphNodeKindMaamar: "מאמר",
    blueprintToggleBtn: "מפת המהלך",
    blueprintAria: "תרשים מהלך הסוגיה במאמר",
    blueprintStageOpening: "פתיחה",
    blueprintStageKushya: "קושיא",
    blueprintStageMashal: "משל / מקור",
    blueprintStageYesod: "יסוד",
    blueprintStageTirutz: "תירוץ",
    blueprintStageAvodah: "עבודה",
    blueprintVeiledLabel: "מוסתר (קנין) — לחץ לחשיפה",
    blueprintSpineSkimBtn: "ראשי פרקים בפנים",
    blueprintSpineSkimTitle: "עמעום הרקע והבלטת משפטי המפתח של המהלך בגוף המאמר",
    blueprintPrevMove: "השלב הקודם במהלך",
    blueprintNextMove: "השלב הבא במהלך",
    blueprintOffscreenPreviewLabel: "תצוגה מקדימה בגוף המאמר:",
    tocTimeBucket: (bucket) =>
      bucket === "5m" ? "5 דק׳" : bucket === "15m" ? "15 דק׳" : "30+ דק׳",
    biurimBandHeading: "ביאורי שם משמואל — כותרות המהלך וביאור מונחים",
    tziyunimBandHeading: "ציוני שם משמואל — הערות ומראי מקומות",
    seeEarlierNoteLink: (noteNum) => `וראה לעיל הערה ${String(noteNum)}`,
    diyukDiffToggleBtn: "השוואת לשון (דיוק)",
    diyukDiffHeading: "השוואת לשון מילה-במילה: שם משמואל מול המקור",
    diyukDiffSmSide: "לשון השם משמואל:",
    diyukDiffSourceSide: "לשון המקור:",
    diyukDiffLegendShared: "תיבה משותפת",
    diyukDiffLegendAdded: "תוספת / שינוי בלשון המחבר",
    diyukDiffLegendOmitted: "דילוג מהמקור",
    pinToStudyDeskBtn: "שולחן לימוד",
    pinInlinePopinBtn: "הצמד מתחת לפסקה",
    unpinPopinBtn: "הסר הצמדה",
    studyDeskAria: "שולחן הלימוד — טורי מקורות מוצמדים",
    collapsePaneBtn: "כווץ טור לשדרה",
    expandPaneBtn: "הרחב טור לימוד",
    backlinksHeading: (n) => `מאמרים המקושרים לכאן — המשך לימוד (${String(n)})`,
    backlinksSubtitle:
      "הפניות עצמיות, מאמרים על אותו פסוק פתיחה וקושיות משותפות לאורך השנים",
    shareLayerBtn: "שיתוף חברותא",
    shareLayerBtnTitle:
      "העתק קישור שיתוף מוצפן (#layer=) עם ההדגשות וההערות האישיות במאמר זה",
    shareLayerCopiedToast: "קישור שיתוף החברותא (#layer) הועתק ללוח!",
    shareLayerEmptyToast:
      "סמן הדגשה או כתוב הערה אישית במאמר כדי ליצור שכבת שיתוף לחברותא",
    sharedLayerBannerLead: (n) =>
      `שכבת חברותא משותפת פעילה (${String(n)} הערות והדגשות)`,
    sharedLayerImportBtn: "שמור להערות שלי",
    sharedLayerDismissBtn: "סגור שכבה",
    sharedLayerImportedToast: (n) =>
      `נשמרו ${String(n)} פריטי חברותא ללימוד האישי`,
    subtabGraphExplorer: "סייר הגרף והשרשראות",
    graphExplorerHeading:
      "סייר גרף הידע התורני (כוונת ציטוט · שלשלת מקורות · גשר קצר ביותר)",
    graphModeScite: "ניתוח כוונת ציטוט (Scite)",
    graphModeGenealogy: "עץ שלשלת המקורות (שכבות 1–7)",
    graphModeBridge: "גשר קצר ביותר בין מאמרים (k=3)",
    graphBridgeFromLabel: "מאמר מוצא:",
    graphBridgeToLabel: "מאמר יעד:",
    graphBridgeFindBtn: "מצא גשרי לימוד",
    graphBridgeNoPath: "לא נמצא מסלול קצר ישיר בין שני המאמרים שנבחרו.",
    graphStartTrailBtn: "הפעל מסלול מודרך בקורא",
    graphTrailBarLabel: (title, cur, total) =>
      `מסלול לימוד: ${title} (${String(cur)}/${String(total)})`,
    graphTrailPrev: "תחנה קודמת",
    graphTrailNext: "תחנה הבאה",
    graphTrailExit: "סיום מסלול",
    printPresetHeading: "תבניות הכנה לשבת ולמגיד שיעור:",
    printPreset1m: "1 דק׳ · ניצוץ לשולחן שבת",
    printPreset5m: "5 דק׳ · דבר תורה תמציתי",
    printPreset30m: "30+ דק׳ · דף חבורה מלא (שתי רצועות)",
    printOptDualBand: "הפרדת רצועות: רצועת ביאורים מעל רצועת ציונים בשני טורים",
    printOptQrCode: "הוסף קוד QR בפינת הדף לחזרה למהדורה הדיגיטלית",
    printQrCaption: "סרוק לחזרה למאמר החי",

    subtabRiver: "נהר השנים",
    riverHeading: "נהר השנים ומטריצת ההשוואה (עת״ר–תרפ״ו)",
    riverSubtitle:
      "התפתחות מאמרי שם משמואל על אותו מקור וקושיא לאורך תקופות סוכטשוב, לודז׳ במלחמה ואוטבוצק, כולל גשרי פרשה ומועד",
    riverShowFullDetailsBtn: "הצג פרטים מלאים",
    riverHideFullDetailsBtn: "הסתר פרטים מלאים",
    riverBridgesOnlyBtn: "גשרי פרשה ומועד בלבד",
    topicsCollapseAllBtn: "כווץ הכל",
    topicsExpandAllBtn: "הרחב הכל",
    topicsFilterAll: "הכל",
    topicsClearFiltersBtn: "נקה סינון",
    topicsFilterByCategoryAria: "סנן לפי קטגוריה",
    topicsGroupByLabel: "קבץ לפי:",
    topicsSortLabel: "מיון:",
    topicsSortDefault: "ברירת מחדל",
    topicsSortCount: "לפי שכיחות",
    topicsSortAlpha: "א–ת",
    topicsSortChrono: "כרונולוגי",
    topicsDensityLabel: "צפיפות:",
    topicsDensityDetailed: "מפורט",
    topicsDensityCompact: "קומפקטי",
    topicsJumpToAria: "קפוץ לקטגוריה",
    topicsCrossTabMatchesLead: "נמצאו תוצאות בלשוניות אחרות:",
    avodahSubFacetLabels: {
      avodah_middot_nefesh: "מידות וכוחות הנפש",
      avodah_torah_mitzvot: "תורה, תפילה ומצוות",
      avodah_galus_geulah: "גלות, גאולה ומשיח",
      avodah_emunah_bitachon: "אמונה, ביטחון והשגחה",
      avodah_teshuvah_tikkun: "תשובה, תיקון ובירור",
      avodah_general: "עבודת ה׳ כללית",
    },
    primerDifficultyLabels: {
      intro: "מבוא ויסוד",
      intermediate: "עיון ביניים",
      deep: "עומק קבלי",
    },
    halachaWorkFamilyLabels: {
      avnei_nezer: "בית אבא (אבני נזר)",
      rambam: "רמב״ם (משנה תורה)",
      halacha_codes: "פוסקים ושולחן ערוך",
      talmud_mishnah: "משנה, ירושלמי ובבלי",
      rishonim_commentary: "ראשונים ומפרשי הש״ס",
      tanach_midrash: "תנ״ך ואגדה בהקשר הלכתי",
      other_halacha: "שו״ת וספרי הלכה אחרים",
    },
    topicsGroupLabels: {
      facet: "נושא",
      sub_facet: "תת-נושא",
      parsha: "פרשה / מועד",
      frequency: "שכיחות",
      alefbet: "א–ת",
      domain: "תחום",
      difficulty: "רמת עומק",
      root_era: "שכבת שורש",
      imagery: "משפחת דימוי",
      nimshal: "נושא הנמשל",
      kind: "סוג שאלה",
      era: "תקופה",
      anchor_tier: "שכבת מקור",
      court: "חצר",
      cue_family: "סוג מקור",
      witness_stream: "זרם",
      witness_count: "מספר עדים",
      stream: "זרם",
      work_family: "סוג חיבור",
      tier: "שכבת מקור",
      book: "ספר / מסכת",
      multi_angle: "זוויות",
      expounder_tier: "סוג מפרש",
      basis: "סוג קשר",
      era_coverage: "פריסת תקופות",
      year_count: "מספר שנים",
      grid: "מפת דורות",
      route: "מסלול",
      hops: "צעדים",
      multi_intent: "כוונות",
    },
    topicsFrequencyLabels: {
      high: "חוזר לעיתים קרובות ⁦(4+)⁩",
      medium: "מופיע במספר מאמרים ⁦(2–3)⁩",
      single: "מופע יחיד ⁦(1)⁩",
    },
    topicsPrimerFreqLabels: {
      high: "נפוץ מאוד (⁦15+⁩ מופעים)",
      medium: "נפוץ (⁦5–14⁩ מופעים)",
      low: "ממוקד (עד 4 מופעים)",
    },
    topicsIdfRarityLabels: {
      ultra: "נדיר במיוחד ⁦(IDF 7+)⁩",
      high: "נדיר ⁦(IDF 6–7)⁩",
      moderate: "קשר בינוני (עד 6)",
    },
    topicsEraCoverageLabels: {
      all_three: "בכל שלוש התקופות",
      two: "שתי תקופות",
      one: "תקופה אחת",
    },
    topicsYearCountLabels: {
      four_plus: "⁦4+⁩ שנים",
      three: "3 שנים",
      two: "2 שנים",
    },
    topicsMultiAngleLabels: {
      multi: "מספר זוויות ביאור ⁦(2+)⁩",
      single: "זווית ביאור אחת",
    },
    topicsWitnessCountLabels: {
      three_plus: "⁦3+⁩ מקורות",
      two: "2 מקורות",
      one: "מקור יחיד",
    },
    topicsExpounderTierLabels: {
      primary: "כולל מפרש ישיר",
      parallel_only: "דרשות מקבילות בלבד",
    },
    topicsHopCountLabels: {
      h2: "2 צעדים",
      h3: "3 צעדים",
      h4: "⁦4+⁩ צעדים",
    },
    topicsMultiIntentLabels: {
      multi: "מספר כוונות ציטוט ⁦(2+)⁩",
      single: "כוונת ציטוט אחת",
    },
    topicsShowAllInGroup: (n) => `הצג את כל ${String(n)} הפריטים`,
    topicsShowLessInGroup: "הצג פחות",
    questionsFilterRecurring: "קושיות חוזרות",
    questionsFilterKushya: "קושיות במאמר",
    questionsFilterParallel: "עיונים והשוואות",
    bridgesFilterRarePairs: "זוגות נדירים",
    bridgesFilterAllStreams: "כל הזרמים",
    mashalFamilyLabels: {
      nature_light: "אור, שמן ומאורות השמים",
      royal_society: "מלכות, מסחר ומלחמה",
      craft_body: "אומן, לבוש וגוף–נשמה",
      general: "משלים ודוגמאות כלליות",
    },
    motifCueFamilyLabels: {
      mefarshim: "מפרשי המקרא והגמרא",
      kabbalah_chachmei_haemet: "זוהר וקבלה (חכמי האמת)",
      rishonim_acharonim: "ראשונים ואחרונים",
      seforim_general: "ספרים ומקורות כלליים",
    },
    riverBasisLabels: {
      calendar_bridge: "גשרי פרשה ↔ מועד",
      kushya_target: "קושיות חוזרות לאורך השנים",
      opening_anchor: "מקור פתיחה חוזר",
    },
    riverFilterGroupsAria: "סנן קבוצות לפי סוג קשר",
    riverBasisCalendarBridge: "גשר פרשה ↔ מועד",
    riverBasisKushyaTarget: "קושיא חוזרת",
    riverBasisOpeningAnchor: "מקור פתיחה",
    dynastyFilterCourtAria: "סנן אדמו״רים לפי חצר",
    dynastyNoMatches: "לא נמצאו אדמו״רים התואמים לסינון.",
    sciteFilterByTierAria: "סנן לפי שכבת מקור",
    genealogyFilterByTierAria: "סנן עץ מקורות לפי שכבה",
    bridgeRouteSectionHeading: (idx, cost) => `מסלול #${String(idx)} · עלות IDF ${cost}`,
    conceptsIndexHeading: "מושגים ונושאים",
    pillarConcepts: "מושגים ויסודות",
    pillarQuestions: "קושיות וחקירות",
    pillarBridges: "הלכה וקשרים",
    pillarLineage: "שלשלת ומפרשים",
    pillarExplore: "התפתחות וגרף",
    biureiMusagimHeading: "ביאורי מושגים — מפתח יסודות",
    dynasticLineageHeading: "מי ומי בשושלת: פשיסחא · קוצק · סוכטשוב",
    subtabPrimers: "ביאורי מושגים",
    subtabDynasty: "מי ומי בשושלת",
    topicsPillarsNavAria: "קטגוריות מפתח הנושאים",
    topicsChildTabsNavAria: "תתי-לשוניות",
    riverCalendarBridgeTag: "גשר פרשה–מועד",
    riverYearsUnit: "שנים",
    riverEraSochatchov: "סוכטשוב (עת״ר–תער״ד)",
    riverEraLodz: "לודז׳ במלחמה (תער״ה–תער״ח)",
    riverEraOtwock: "אוטבוצק (עטר״ת–תרפ״ו)",
    riverLegendSelfRef: "הפניה עצמית מפורשת",
    riverLegendEvolution: "התפתחות בין-שנתית / גשר מועד",
    riverSvgAria: (title) => `נהר השנים עבור ${title}`,
    riverLoadingHint: "טוען מטריצת השוואה בין-שנתית...",
    riverEmptyHint: "לא נמצאו קבוצות בין-שנתיות התואמות לסינון.",
    matrixFacetCatalyst: "מקור הפתיחה",
    matrixFacetKushya: "הקושיא",
    matrixFacetYesod: "היסוד המרכזי",
    matrixFacetAvodah: "עבודת ה׳",
    matrixFacetCitations: "מקורות משותפים מול ייחודיים",
    matrixSharedCitations: "משותפים",
    matrixUniqueCitations: "ייחודיים לשנה זו",
    matrixMobileYearTabsAria: "בחירת שנה להשוואה",
    moreYearsOnSourceBadge: (n) => `עוד שנים על מקור זה (${String(n)})`,
    moreYearsOnSourceTitle: "פתח השוואה בין-שנתית ונהר השנים עבור מאמר זה",
    liturgyCategoryHe: "סידור ופיוט",
    liturgyCategoryEn: "סידור ופיוט",
    stanceAgrees: "מסכים",
    stanceExpands: "מרחיב",
    stanceDisagrees: "חולק",
    stanceParallel: "קריאה מקבילה",
    supercommentaryOnPrefix: (base) => `מפרש על ${base}`,
    disputationToggleBtn: "השוואת שיטות (2 טורים)",
    disputationListBtn: "תצוגת רשימה",
    disputationViewTitle: "עימות והשוואת שיטות",
    disputationSmHeading: "שיטת שם משמואל",
    disputationContrastHeading: "שיטה חולקת",
    disputedPhrasePrefix: "נקודת המחלוקת:",
    girsaKindIntentional: "שינוי מכוון לדרוש",
    girsaKindAlternative: "גרסה אחרת במקורות",
    girsaKindMemory: "ציטוט מזיכרון",
    girsaKindExact: "ציטוט מדויק",
    girsaProvBlind: "מאומת עיוורת",
    girsaProvHeuristic: "סיווג אוטומטי",
    corrSectionAria: "מפת התאמות אינטראקטיבית במאמר",
    corrKindHalacha: "הלכה ⇄ חסידות",
    corrKindMashal: "משל ⇄ נמשל",
    corrHalachaColumn: "יסוד ההלכה",
    corrChassidusColumn: "תרגום לחסידות",
    corrMashalColumn: "המשל",
    corrNimshalColumn: "הנמשל",
    corrProvenanceVerified: "מאומת עיוורת",
    corrProvenanceStructural: "מיפוי מבני",
    corrClickHint: "רחף או לחץ על שורה להארת ההקבלה וקפיצה לקטע המוכיח במקור",
    implicitAllusionBadge: "רמז ענייני",
    sciteFilterAll: "כל הכוונות",
    sciteFilterLiturgyOnly: "סידור ופיוט בלבד",
  },

  en: {
    pageTitle:
      "Interactive Study Edition — Shem MiShmuel",
    brandEmblem: "SM",
    brandMain: "Shem MiShmuel",
    brandSub:
      "R' Shmuel Bornsztain of Sochatchov · Vocalized & Blind-Verified Edition",
    brandSubShort: "Sochatchov · Study Edition",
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
    githubLinkTitle: "Source code on GitHub",
    trustDefault: "Blind Verification Active",
    trustSummary: (m, links) =>
      `${m.toLocaleString("en-US")} Discourses · ${links.toLocaleString("en-US")} Verified Links`,
    trustCompact: (_m, links) => `${links.toLocaleString("en-US")} verified`,
    langSwitchTitle: "UI Labels Language: Hebrew / English (L)",
    nikudBtn: "Nikud",
    nikudBtnTitle: "Show / Hide Vowel Points (Nikud) in Source (N)",
    punctBtn: "Punctuation",
    punctBtnTitle: "Show / Hide Modern Punctuation & Paragraph Breaks (P)",
    subSegBadge: (_segG, subIdx, segN) =>
      `Seg. ${String(segN ?? subIdx)}.${String(subIdx)}`,
    fontSizeAria: "Font size",
    fontDec: "A−",
    fontInc: "A+",
    fontDecTitle: "Decrease font size",
    fontIncTitle: "Increase font size",
    themeBtnTitle: "Cycle color theme (T)",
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
    tocCountMaamarim: (n) =>
      `${String(n)} ${n === 1 ? "discourse" : "discourses"}`,
    tocYearPrefix: (yrHe) => (yrHe ? `Year ${yrHe}` : "Year"),
    tocItemMeta: (mins, cits) =>
      `${String(mins)} min · ${String(cits)} ${cits === 1 ? "source" : "sources"}`,
    tocDhPrefix: "Opening:",
    tocNoMatches: "No discourses match your search.",
    tocFutureParshiyos:
      "Ready for incoming discourses as additional volumes are added",

    studyModeAria: "Study mode",
    modeElucidated: "Study Edition",
    modeElucidatedTitle:
      "Vocalized source text paired with per-paragraph marginal guideposts and surgical term glosses",
    modePure: "Source Text Only",
    modePureTitle:
      "Clean sefer page with hover abbreviation & term-gloss popovers and on-demand marginal notes",
    modeKinyan: "Kinyan Mode",
    modeKinyanTitle:
      "Beit Midrash active study mode: progressively reveal questions, core principle, and marginal notes",
    printBtn: "Print Study Sheet",
    printBtnTitle: "Print this discourse with its sources as a study sheet",
    loadingCorpus: "Loading Shem MiShmuel corpus...",
    loadingMaamarPrefix: "Opening discourse:",
    loadError: (msg) => `Error loading dataset: ${msg}`,

    folioCenterTitle: "Shem MiShmuel",
    folioSecYear: (secHe, yrHe, secEn, yrNum) => {
      const yrDisp =
        formatHebrewYearDisplay(yrHe) ||
        (yrNum !== undefined && yrNum !== null && yrNum !== 0
          ? formatNumericHebrewYear(yrNum)
          : "");
      return `${secEn ?? secHe}${yrDisp !== "" ? ` · ${yrDisp}` : ""}`;
    },
    chapterSiblingBadge: (idx, total) =>
      `Discourse ${String(idx)} of ${String(total)} in Chapter`,
    mavoTitle: "Discourse Introduction & Route Map (Mavo)",
    mavoOpeningAnchor: (refUi) => `Opening Source: ${refUi} ↗`,
    kinyanVeilLead: "Kinyan Mode Active:",
    kinyanVeilBody:
      "Read the primary Shem MiShmuel text and Sefaria sources first, and try to identify the questions and core principle on your own.",
    kinyanRevealMavo: "Reveal Questions & Core Yesod",
    kushyaCardTitle:
      "Click to highlight the question and resolution segments in the text",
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
    remezDrawerLabel: "Allusions & Parallels:",
    iyunFilterAll: "All",
    iyunCourtAll: "All Courts",
    oralTraditionBadge: "Oral Tradition",
    sefariaSegLink: "Sefaria ↗",
    sefariaSegTitle: "Open this segment on Sefaria.org",
    segPermalinkTitle: (segG, segN) =>
      `Direct link to Segment ${segN !== undefined ? String(segN) : segG}`,
    subSegPermalinkTitle: (segG, subIdx, segN) =>
      `Direct link to Segment ${segN !== undefined ? String(segN) : segG}.${String(subIdx)}`,

    hearotHeading: "Citations & Marei Mekomos",
    badgeUnconfirmed: "Source Text Unavailable",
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
    blindReportBtn: (tot) => `Blind Verifier Audit (${String(tot)}/10)`,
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
    unavailContextLabel: (segN) =>
      `Context in Shem MiShmuel (Segment ${String(segN)}):`,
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
    unavailLeadsToggle: (n) =>
      `Unverified Partial Leads for Manual Inspection (${String(n)})`,
    unavailLeadsDisclaimer:
      "These partial textual leads did not meet deterministic verification thresholds — verify manually before adopting.",
    unavailSearchLabel: "Direct Search Links to Locate Source Text:",
    unavailOtherAppearances: (n) =>
      `Other Discourses in This Edition Citing This Source (${String(n)}):`,
    methodDeterministic: "Deterministic Exact Match",
    methodBlindAgent: "Verified by Blind Agent",
    quoteInSmLabel: (segG, segN) =>
      `Quoted in Shem MiShmuel (Segment ${segN !== undefined ? String(segN) : segG}):`,
    girsaBannerPrefix: "Textual Variant & Diyuk Note:",
    openFullChapterSefaria: "Open Full Chapter on Sefaria ↗",
    openSourceOnProvider: (prov) => `Open Source on ${prov} ↗`,
    openInProvider: (prov) => `Open in ${prov} ↗`,
    otherAppearancesLabel: (n) =>
      `Other Discourses Citing This Source (${String(n)}):`,
    quotedInWitnessesLabel: "Quoted via:",
    expoundingSourcesLabel: (n) =>
      `Expounding Sources Along Similar Lines (${String(n)}):`,
    expounderPrimaryBadge: "Direct Expounder",
    expounderParallelBadge: "Parallel Drasha",
    sameAngleGroupLabel: "Same Interpretive Angle",
    otherAnglesGroupLabel: "Other Angles",
    auditReceiptHeader: (aid) => `Context-Free Verifier Receipt (${aid}):`,
    auditDetChecks: (pct) =>
      `Local Sefaria DB Check: ✓ | Character Overlap: ${String(pct)}%`,
    auditDetChecksExternal: (prov, pct) =>
      `${prov} Corpus Verification: ✓ | Character Overlap: ${String(pct)}%`,
    auditDetChecksUnavailable:
      "Connected Open Corpora Check: ✗ (Full source text unavailable)",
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
      "Systematic index of Sochatchov–Kotzk–Maharal concepts, discourse questions, and Halacha-to-Chassidus bridges across the Sefer",
    subtabConcepts: "Concepts & Topics",
    subtabQuestions: "Questions & Inquiries",
    subtabBridges: "Halacha–Chassidus Bridges",
    subtabMeshalim: "Parables (Meshalim)",
    subtabLineage: "Lineage Triads",
    subtabExpounders: "Expounders & Angles Map",
    expoundersGraphHeading:
      "Shared Citations, Expounders & Interpretive Angles",
    subtabMotifs: "Collective Sources (Sefarim)",
    collectiveMotifsHeading:
      "Collective Classical Sources & Recurring Kushyos Across Years",
    additionalWitnessesLabel: (n) =>
      `Additional Classical Sources (${String(n)})`,
    motifCrossYearsLabel: (n) =>
      `Also Discussed in Shem MiShmuel (${String(n)})`,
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
    loadingQuestions:
      "Collecting questions and inquiries across all discourses...",
    kindDiscourseKushya: "Discourse Question (Kushya)",
    kindParallelIyun: (seferUi) => `Chassidic Parallel (${seferUi})`,
    fromMaamarPrefix: "From:",
    loadingBridges: "Loading Halacha–Chassidus bridges...",
    bridgeMaamarPrefix: "Discourse:",
    citedViaLabel: "Cited via:",
    slipCitesLabel: "Cites:",
    chainChildrenLabel: "Inner sources quoted via this link:",
    unavailableIntermediaryHint: "Intermediary source text unavailable",
    verbalDiyukBadge: (phrase) =>
      phrase ? `Verbal Diyuk: “${phrase}”` : "Verbal Diyuk",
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
    sourceSearchPlaceholder:
      "Search verse, tractate, daf, Midrash, or Chassidic work...",
    allSourcesPill: "All Sources",
    openInSefaria: "Open on Sefaria ↗",
    noSourcesFound: "No matching source citations found.",

    themesHeroTitle: "Thematic Pathways Across the Sefer",
    themesHeroSub:
      "Curated multi-discourse constellations across the Sefer revolving around a shared conceptual axis, arranged as progressive study pathways",
    themeBadgeCount: (n) => `Thematic Pathway · ${String(n)} Discourses`,
    themeCoherenceBadge: (pct) => `Verified Coherence (${String(pct)}%)`,
    themeCoreQuestion: "Shared Core Question:",
    themeChronoEvolution: "Chronological Evolution:",
    themePathwayHeading: "Recommended Study Pathway:",
    themeStartPathwayBtn: "Start Guided Study Pathway →",
    themeStepLabel: (stepNum, _stepG, roleLbl) =>
      `Step ${String(stepNum)} · ${roleLbl}`,
    themeContrastiveLead: "Contrastive Polarity:",
    themeExemplarsLead: "Cross-Section Exemplars:",
    graphPredicateFilterAll: "All Predicates",

    modalHeading: "Edition Provenance & Blind Verification",
    modalSourceLicense: "Primary Source & License:",
    modalPrimarySourceVal:
      "Sefer Shem MiShmuel, First Printing, Piotrków 1927–1934 (via Sefaria Open Library — Public Domain)",
    modalNikudEngine: "Vocalization Pipeline:",
    modalNikudVal:
      "Dicta Rabbinic Nakdan + Strict Consonant-Invariance Gate (0 spelling mutations)",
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
    focusBtn: "Focus",
    focusBtnTitle: "Focus Mode: Collapse Table of Contents (F)",
    shortcutsBtnTitle: "Keyboard Shortcuts (?)",
    prevCitTitle: "Previous Citation ([)",
    nextCitTitle: "Next Citation (])",
    dockDrawerTitle: "Dock Pane Side-by-Side",
    themeSepiaShort: "Sepia",
    markLearned: "Mark Learned",
    learnedBadge: "Learned",
    returnToLabel: "Return to:",
    continueReadingLabel: "Continue reading:",
    kinyanRevealAll: "Reveal All",
    kinyanResetAll: "Reset",
    kinyanPinnedPrefix: "Active Kushya:",
    copyWithCitBtn: "Copy with Citation",
    highlightBtn: "Highlight",
    personalNoteBtn: "Note",
    bookmarkBtn: "Bookmark",
    copiedToast: "Copied passage with citation",
    highlightAddedToast: "Highlight saved",
    noteSavedToast: "Personal note saved",
    bookmarkAddedToast: "Bookmark added",
    bookmarkRemovedToast: "Bookmark removed",
    personalNoteTitle: "Personal Margin Note",
    personalNotePlaceholder:
      "Write a personal hiddush, question, or note on this segment...",
    saveBtn: "Save",
    deleteBtn: "Delete",
    cancelBtn: "Cancel",
    searchModalTitle: "Full-Text Sefer Search",
    searchModalPlaceholder:
      "Search Hebrew words or phrases (nikud-insensitive)...",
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
    printDoBtn: "Print Now",
    studyHubTitle: "My Study — Bookmarks, Notes & Progress",
    studyTabBookmarks: "Bookmarks",
    studyTabNotes: "Notes",
    studyTabLearned: "Progress",
    studyTabBackup: "Backup & Offline",
    exportJsonBtn: "Export JSON",
    importJsonBtn: "Import JSON",
    cacheOfflineBtn: "Download All for Offline Reading",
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
    reportMistakeSegBtn: "Report mistake in segment",
    reportMistakeSelBtn: "Report mistake",
    reportMistakeItemBtn: "Report mistake",
    mistakeLocationLabel: "Location & Target",
    mistakeCategoryLabel: "Mistake Category",
    mistakeSelectedTextLabel: "Quoted / Selected Text (optional)",
    mistakeSelectedTextPlaceholder:
      "Paste or type the affected word or phrase...",
    mistakeContextLabel: "Optional Context",
    mistakeContextPlaceholder:
      "Briefly describe what is wrong or what the fix should be (optional)...",
    mistakeSubmitBtn: "Save to Collection",
    mistakeUpdateBtn: "Update Report",
    mistakeCopyPromptBtn: (n) => `Copy for AI (${String(n)})`,
    mistakeCopyJsonBtn: "{ } Copy JSON",
    mistakeExportJsonBtn: "Export JSON",
    mistakeImportJsonBtn: "Import JSON",
    mistakeClearAllBtn: "Clear All",
    mistakeClearConfirmPrompt: (n) => `Delete all ${String(n)} saved reports?`,
    mistakeClearConfirmBtn: "Confirm Clear",
    mistakeFilterAll: "All",
    mistakeEditBtn: "Edit",
    mistakeEmptyState:
      "No mistakes collected yet. Report from any segment, text selection, source/parallel slip, pinned tooltip, or press R.",
    mistakeSavedToast: (n) => `Mistake saved (${String(n)} total)`,
    mistakeUpdatedToast: "Mistake updated",
    mistakeDeletedToast: "Mistake removed",
    mistakeClearedToast: "Mistake collection cleared",
    mistakeCopiedPromptToast: (n) =>
      `Copied ${String(n)} reports for AI to clipboard`,
    mistakeCopiedJsonToast: "Copied mistakes JSON to clipboard",
    mistakeImportedToast: (n) => `Imported ${String(n)} reports`,
    mistakeCopyErrorToast: "Unable to copy to clipboard",
    slipTabWitnesses: (n) => `Witnesses (${String(n)})`,
    slipTabExpounders: (n) => `Expounders (${String(n)})`,
    slipTabParallels: (n) => `Parallels (${String(n)})`,
    slipTabInSefer: (n) => `In Sefer (${String(n)})`,
    slipTabVerification: "Verification",
    slipTabSearch: "Search",
    slipTabBiur: "Elucidation",
    slipTabContext: "Context & Verification",
    slipShowMore: "Show more",
    slipShowLess: "Show less",
    slipVerifiedDeterministic: (pct) =>
      `Deterministic match (${String(pct)}% overlap)`,
    slipVerifiedBlind: "Verified by Blind Agent",
    slipUnconfirmedNote:
      "This citation is awaiting full automatic verification.",
    slipUnavailableNote:
      "Full source text is unavailable in open digital editions.",
    slipFullAuditLink: "Full Audit Receipt",
    slipPrevOverlap: "Previous citation in span",
    slipNextOverlap: "Next citation in span",
    slipPrevBtn: "Prev",
    slipNextBtn: "Next",
    slipCitCounter: (cur, total) =>
      `Citation ${String(cur)} of ${String(total)}`,
    slipOverlapLabel: (cur, total) =>
      `Source ${String(cur)} of ${String(total)} on this phrase`,
    slipOpenSefariaShort: "Sefaria",
    slipOpenSourceShort: (prov) => prov,
    slipShowSnippet: "Show snippet",
    slipLoadingSnippet: "Loading snippet...",
    slipNoSnippet: "No preview available.",
    slipCloseNestedLabel: "Back to previous note",
    slipStackContextLabel: (count) => `Context (${String(count)})`,
    slipResizeHandleLabel: "Drag to resize popup (double-click to reset)",
    prefsLanguageLabel: "Interface Language",
    prefsTextLabel: "Source Text",
    prefsScaleLabel: "Font Size",

    readingLensAria: "Reading lens and apparatus density",
    lens0Label: "Clean Page",
    lens0Title:
      "0: Clean Page (Daf Naki) — pure source text without subheadings or footnotes",
    lens1Label: "Elucidation",
    lens1Title:
      "1: Elucidation (Biur) — nikud, punctuation, inline subheadings, and lexical glosses",
    lens2Label: "Sources",
    lens2Title:
      "2: Sources (Makor & Tziyun) — adds Mavo, inline citations, and Marei Mekomos",
    lens3Label: "Beit Midrash",
    lens3Title:
      "3: Beit Midrash — full study edition with Iyunim, parallels, expounders, and backlinks",
    lens4Label: "Critical",
    lens4Title:
      "4: Critical Apparatus — adds inline [צ״ל] print-typo brackets and auto-expanded quote word-diff",
    prefsInlineSubheadings: "Inline Section Subheadings",
    prefsPivotBold: "Bold Discourse Pivots (X-Ray rhetorical hinges)",
    wordLookupBtn: "Word Lookup",
    wordLookupBtnTitle:
      "Look up any word in the Shem MiShmuel Concordance & Sefaria Lexicon (Alt+Click)",
    wordLookupDialogTitle: (word) => `Word Lookup: ${word}`,
    wordLookupTabCorpus: (n) => `In Shem MiShmuel (${String(n)})`,
    wordLookupTabLexicon: "Sefaria Lexicon (Jastrow / Arukh)",
    wordLookupInCurrentMaamar: "In This Discourse:",
    wordLookupInCorpus: "Across Shem MiShmuel:",
    wordLookupNoCorpusHits:
      "No additional occurrences indexed in the offline concordance.",
    wordLookupLoadingLexicon: "Querying live Sefaria Words/Lexicon API...",
    wordLookupOfflineHint:
      "Live Sefaria Lexicon API is unreachable offline — the internal Shem MiShmuel concordance remains fully available.",
    wordLookupNoLexiconHits:
      "No Sefaria lexicon definitions returned for this form.",
    compassBtn: "Compass",
    compassBtnTitle: "Open 4-quadrant typed ego-graph around this discourse",
    compassHeading:
      "4-Quadrant Discourse Compass (Roots · Predecessors · Evolutions · Concepts)",
    compassQuadTop: "Classical Roots (Tanach, Bavli, Midrash, Zohar)",
    compassQuadRight: "Lineage Predecessors & Earlier Years",
    compassQuadLeft: "Later Years & Practical Avodah",
    compassQuadBottom: "Shared Concepts, Meshalim & Halacha Bridges",
    compassEmptyQuad: "No direct neighbors in this quadrant for this discourse",
    compassStartTrail: "Start Guided Trail",
    compassBackBtn: "Back",
    compassJumpCenterHint: "Current Discourse",
    compassPopupOpenInSefaria: "Open Full Source on Sefaria",
    compassPopupOpenFullFootnote: "Open Full Footnote",
    compassPopupOpenFullSource: "Open Full Discourse",
    compassPopupCenterInCompass: "Center in Compass",
    compassPopupJumpToSeg: (segLabel) => `Jump to ${segLabel}`,
    compassPopupSearchSources: "All occurrences in Sources",
    compassPopupConnectedDiscourses: "More discourses connected in graph",
    compassPopupRelatedConcepts: "Related concepts in graph",
    compassPopupSharedBridges: "Shared graph nodes between discourses",
    compassPopupLoadingTarget: "Loading relevant fragment…",
    compassPopupUnavailableNote: "Full source text is not automatically available for this reference.",
    compassPopupSearchExternal: "Search Sefaria",
    compassPopupNoFragment: "No direct excerpt stored — open the full source or explore connected discourses.",
    compassPopupCurrentCenter: "Current Center",
    compassPopupGraphDegree: (count) => `${String(count)} discourses in graph`,
    compassPopupEdgeLabel: (edgeKind) => {
      const m: Readonly<Record<string, string>> = {
        quotes_verbatim_corroboration: "Verbatim Corroboration",
        extracts_verbal_diyuk: "Verbal Diyuk",
        targets_with_kushya: "Targets with Kushya",
        resolves_contradiction_with: "Resolves Contradiction",
        echoes_without_naming: "Implicit Allusion",
        transmits_via_intermediary: "Via Intermediary",
        qualifies_scope: "Qualifies Scope",
        reinterprets_baal_drush: "Chassidic Reinterpretation",
        reinterprets_or_supports: "Expounds & Supports",
        parallel_iyun: "Parallel (Iyun)",
        parallel_ayen_od: "See Also",
        self_ref: "Self-Reference",
        cross_year_evolution: "Cross-Year Evolution",
        calendar_bridge: "Calendar Bridge",
        work_lineage: "Work Lineage",
        author_of: "Author",
        court_member: "Chassidic Court",
        interprets_via_angle: "Interpretive Angle",
        angle_on_source: "Angle on Source",
        expounds_angle: "Expounds Angle",
        kushya_anchors_source: "Kushya Source Anchor",
        motif_witness: "Shared Motif Witness",
        halacha_bridge: "Halacha–Chassidus Bridge",
        shares_topic: "Shared Concept",
        raises_kushya: "Shared Kushya",
        uses_mashal: "Shared Mashal",
        shares_motif: "Shared Motif",
        resolves_tension: "Resolves Tension",
        builds_on_avnei_nezer: "Builds on Avnei Nezer",
        extends_maharal: "Extends Maharal",
        transfers_halachic_operator: "Transfers Halachic Operator",
        reinterprets_pasuk_via: "Reinterprets Verse via Chassidus",
        contrasts_with: "Contrasts Polarity",
        co_develops: "Co-Develops in Same Year",
        evolves_into: "Evolves Into Later Discourse",
        verified: "Verified Connection",
        inferred: "Inferred Connection",
      };
      return m[edgeKind] ?? edgeKind.replace(/_/g, " ");
    },
    graphNodeBreadcrumbAria: "Graph topic page navigation",
    graphNodeBackToMaamar: "Back to discourse:",
    graphNodeBrowseIndex: "View in Full Index",
    graphNodeLoading: "Loading graph connections…",
    graphNodeConnectionsCount: (count) => `${String(count)} connected discourses`,
    graphNodeAliasesLabel: "Also known as",
    graphNodeSummaryHeading: "Summary & Explanation",
    graphNodePrimarySourceHeading: "Primary Graph Source",
    graphNodeDiscoursesHeading: "Connected Discourses",
    graphNodeNoDiscourses: "No discourses are directly linked to this node.",
    graphNodeRelatedHeading: "Related Concepts via Graph",
    graphNodeNoRelated: "No nearby related nodes found.",
    graphNodeSourcesHeading: "Classical Sources & Works",
    graphNodeNoSources: "No connected classical sources found.",
    graphNodeDirectSource: "Direct source",
    graphNodeSharedSource: "Shared across discourses",
    graphNodeSearchInSources: "Search in Sources",
    graphNodeOpenInGraph: "Open in Topic Graph",
    graphNodeConstellationAria: "Interactive related concepts constellation graph",
    graphNodeViewGraph: "Graph",
    graphNodeViewList: "List",
    graphNodeOverflowLabel: (count) => `${String(count)} more related concepts`,
    graphNodeConnectedVia: (titleHe) => `Via discourse: ${titleHe}`,
    graphNodeAllKinds: "All",
    graphNodeLoadingSourceSnippet: "Loading source excerpt…",
    expoundersOpenAngleInGraph: "Open angle in graph",
    expoundersViewSnippetAria: "Open source snippet popup",
    graphNodeKindTopic: "Shared Concept",
    graphNodeKindKushya: "Kushya",
    graphNodeKindMashal: "Mashal",
    graphNodeKindHalacha: "Halacha Bridge",
    graphNodeKindMotif: "Shared Motif",
    graphNodeKindAngle: "Interpretive Angle",
    graphNodeKindSource: "Classical Source",
    graphNodeKindWork: "Work",
    graphNodeKindAuthor: "Author",
    graphNodeKindCourt: "Chassidic Court",
    graphNodeKindMaamar: "Discourse",
    blueprintToggleBtn: "Blueprint",
    blueprintAria: "Discourse argument blueprint",
    blueprintStageOpening: "Opening",
    blueprintStageKushya: "Kushya",
    blueprintStageMashal: "Mashal / Makor",
    blueprintStageYesod: "Yesod",
    blueprintStageTirutz: "Tirutz",
    blueprintStageAvodah: "Avodah",
    blueprintVeiledLabel: "Veiled (Kinyan) — click to reveal",
    blueprintSpineSkimBtn: "Spine Skim",
    blueprintSpineSkimTitle: "Dim surrounding prose to skim keystone argument phrases in context",
    blueprintPrevMove: "Previous argument step",
    blueprintNextMove: "Next argument step",
    blueprintOffscreenPreviewLabel: "In-text phrase preview:",
    tocTimeBucket: (bucket) =>
      bucket === "5m" ? "5 min" : bucket === "15m" ? "15 min" : "30+ min",
    biurimBandHeading: "Biurei Shem MiShmuel — Flow Steps & Lexical Glosses",
    tziyunimBandHeading: "Tziyunei Shem MiShmuel — Sources & Cross-References",
    seeEarlierNoteLink: (noteNum) => `See above, note ${String(noteNum)}`,
    diyukDiffToggleBtn: "Word Diff (Diyuk)",
    diyukDiffHeading: "Token-Level Quote vs. Source Comparison",
    diyukDiffSmSide: "In Shem MiShmuel:",
    diyukDiffSourceSide: "Primary Source:",
    diyukDiffLegendShared: "Shared token",
    diyukDiffLegendAdded: "Author addition / shift",
    diyukDiffLegendOmitted: "Source omission",
    pinToStudyDeskBtn: "Study Desk",
    pinInlinePopinBtn: "Pin Inline",
    unpinPopinBtn: "Unpin",
    studyDeskAria: "Study Desk — Pinned Sliding Source Panes",
    collapsePaneBtn: "Collapse to spine",
    expandPaneBtn: "Expand study pane",
    backlinksHeading: (n) =>
      `Connected Discourses — Just Keep Reading (${String(n)})`,
    backlinksSubtitle:
      "Incoming self-references, shared opening verses, and recurring questions across years",
    shareLayerBtn: "Chavrusa Share",
    shareLayerBtnTitle:
      "Copy compressed #layer= standoff link with your highlights and notes on this discourse",
    shareLayerCopiedToast:
      "Chavrusa standoff link (#layer) copied to clipboard!",
    shareLayerEmptyToast:
      "Add a highlight or personal note on this discourse first to share a Chavrusa layer",
    sharedLayerBannerLead: (n) =>
      `Shared Chavrusa Standoff Layer Active (${String(n)} annotations)`,
    sharedLayerImportBtn: "Import to My Study",
    sharedLayerDismissBtn: "Dismiss Layer",
    sharedLayerImportedToast: (n) =>
      `Imported ${String(n)} Chavrusa annotations`,
    subtabGraphExplorer: "Graph & Genealogy Explorer",
    graphExplorerHeading:
      "Torah Knowledge Graph Explorer (Scite Intent · Tier 1–7 Genealogy · Shortest-Path Bridge)",
    graphModeScite: "Scite Citation-Intent Explorer",
    graphModeGenealogy: "Tier 1–7 Citation Genealogy Tree",
    graphModeBridge: "IDF Shortest-Path Bridge (k=3)",
    graphBridgeFromLabel: "From Discourse:",
    graphBridgeToLabel: "To Discourse:",
    graphBridgeFindBtn: "Find Study Bridges",
    graphBridgeNoPath:
      "No direct multi-hop bridge found between the two selected discourses.",
    graphStartTrailBtn: "Launch Guided Trail in Reader",
    graphTrailBarLabel: (title, cur, total) =>
      `Graph Trail: ${title} (${String(cur)}/${String(total)})`,
    graphTrailPrev: "Prev Stop",
    graphTrailNext: "Next Stop",
    graphTrailExit: "Exit Trail",
    printPresetHeading: "Shabbos & Maggid Shiur Presets:",
    printPreset1m: "1 min · Shabbos Table Spark",
    printPreset5m: "5 min · Concise Dvar Torah",
    printPreset30m: "30+ min · Full Dual-Band Chaburah",
    printOptDualBand:
      "Dual-band separation (2-column Biurim above 2-column Tziyunim)",
    printOptQrCode:
      "Include corner SVG QR code linking back to the live digital edition",
    printQrCaption: "Scan to open live discourse",

    subtabRiver: "Cross-Year River",
    riverHeading: "Cross-Year River & Comparative Matrix (עת״ר–תרפ״ו)",
    riverSubtitle:
      "Track how Shem MiShmuel revisits the same opening source and question across pre-WWI Sochatchov, wartime Łódź, and post-war Otwock, including Parsha–Moed bridges",
    riverShowFullDetailsBtn: "Show Full Details",
    riverHideFullDetailsBtn: "Hide Full Details",
    riverBridgesOnlyBtn: "Parsha ↔ Moed Bridges Only",
    topicsCollapseAllBtn: "Collapse All",
    topicsExpandAllBtn: "Expand All",
    topicsFilterAll: "All",
    topicsClearFiltersBtn: "Clear Filters",
    topicsFilterByCategoryAria: "Filter by category",
    topicsGroupByLabel: "Group by:",
    topicsSortLabel: "Sort:",
    topicsSortDefault: "Default",
    topicsSortCount: "Most Items",
    topicsSortAlpha: "A–Z",
    topicsSortChrono: "Chronological",
    topicsDensityLabel: "Density:",
    topicsDensityDetailed: "Detailed",
    topicsDensityCompact: "Compact",
    topicsJumpToAria: "Jump to category",
    topicsCrossTabMatchesLead: "Matches in other tabs:",
    avodahSubFacetLabels: {
      avodah_middot_nefesh: "Character & Inner Soul",
      avodah_torah_mitzvot: "Torah, Prayer & Mitzvos",
      avodah_galus_geulah: "Exile & Redemption",
      avodah_emunah_bitachon: "Faith, Trust & Providence",
      avodah_teshuvah_tikkun: "Teshuvah & Rectification",
      avodah_general: "General Avodah",
    },
    primerDifficultyLabels: {
      intro: "Introductory",
      intermediate: "Intermediate",
      deep: "Deep Kabbalah",
    },
    halachaWorkFamilyLabels: {
      avnei_nezer: "Avnei Nezer (Sochatchov)",
      rambam: "Rambam (Mishneh Torah)",
      halacha_codes: "Halachic Codes & Shulchan Aruch",
      talmud_mishnah: "Mishnah, Yerushalmi & Bavli",
      rishonim_commentary: "Rishonim & Talmudic Commentators",
      tanach_midrash: "Tanakh & Aggadah in Halacha",
      other_halacha: "Other Halachic Works",
    },
    topicsGroupLabels: {
      facet: "Topic",
      sub_facet: "Sub-Facet",
      parsha: "Parsha / Moed",
      frequency: "Frequency",
      alefbet: "Alef-Bet",
      domain: "Domain",
      difficulty: "Depth",
      root_era: "Root Era",
      imagery: "Imagery",
      nimshal: "Nimshal Theme",
      kind: "Question Kind",
      era: "Historical Era",
      anchor_tier: "Source Tier",
      court: "Court",
      cue_family: "Cue Family",
      witness_stream: "Stream",
      witness_count: "Witnesses",
      stream: "Stream",
      work_family: "Work Family",
      tier: "Source Tier",
      book: "Book / Tractate",
      multi_angle: "Angles",
      expounder_tier: "Expounder Type",
      basis: "Relation Type",
      era_coverage: "Era Span",
      year_count: "Years",
      grid: "Generation Grid",
      route: "Route",
      hops: "Hop Count",
      multi_intent: "Intents",
    },
    topicsFrequencyLabels: {
      high: "Core Recurring (4+)",
      medium: "Multiple Discourses (2–3)",
      single: "Single Occurrence (1)",
    },
    topicsPrimerFreqLabels: {
      high: "Very Frequent (15+)",
      medium: "Frequent (5–14)",
      low: "Focused (≤ 4)",
    },
    topicsIdfRarityLabels: {
      ultra: "Very Rare (IDF 7+)",
      high: "Rare (IDF 6–7)",
      moderate: "Moderate (< 6)",
    },
    topicsEraCoverageLabels: {
      all_three: "Spans All 3 Eras",
      two: "2 Eras",
      one: "Single Era",
    },
    topicsYearCountLabels: {
      four_plus: "4+ Years",
      three: "3 Years",
      two: "2 Years",
    },
    topicsMultiAngleLabels: {
      multi: "Multiple Angles (2+)",
      single: "Single Angle",
    },
    topicsWitnessCountLabels: {
      three_plus: "3+ Witnesses",
      two: "2 Witnesses",
      one: "Single Witness",
    },
    topicsExpounderTierLabels: {
      primary: "Has Primary Expounder",
      parallel_only: "Parallel Drashot Only",
    },
    topicsHopCountLabels: {
      h2: "2 Hops",
      h3: "3 Hops",
      h4: "4+ Hops",
    },
    topicsMultiIntentLabels: {
      multi: "Multiple Intents (2+)",
      single: "Single Intent",
    },
    topicsShowAllInGroup: (n) => `Show all ${String(n)}`,
    topicsShowLessInGroup: "Show less",
    questionsFilterRecurring: "Recurring Matrix",
    questionsFilterKushya: "Discourse Kushyos",
    questionsFilterParallel: "Chassidic Parallels",
    bridgesFilterRarePairs: "Rare Pairs",
    bridgesFilterAllStreams: "All Streams",
    mashalFamilyLabels: {
      nature_light: "Light, Oil & Heavenly Luminaries",
      royal_society: "Royalty, Commerce & Battle",
      craft_body: "Craft, Garment & Body–Soul",
      general: "General Parables",
    },
    motifCueFamilyLabels: {
      mefarshim: "Classical Commentators (Mefarshim)",
      kabbalah_chachmei_haemet: "Zohar & Kabbalah",
      rishonim_acharonim: "Rishonim & Acharonim",
      seforim_general: "General Sefarim & Works",
    },
    riverBasisLabels: {
      calendar_bridge: "Parsha ↔ Moed Bridges",
      kushya_target: "Recurring Kushya Cycles",
      opening_anchor: "Opening Source Cycles",
    },
    riverFilterGroupsAria: "Filter groups by relation type",
    riverBasisCalendarBridge: "Parsha ↔ Moed Bridge",
    riverBasisKushyaTarget: "Recurring Kushya",
    riverBasisOpeningAnchor: "Opening Source",
    dynastyFilterCourtAria: "Filter masters by court",
    dynastyNoMatches: "No masters match your filter.",
    sciteFilterByTierAria: "Filter by source tier",
    genealogyFilterByTierAria: "Filter genealogy roots by tier",
    bridgeRouteSectionHeading: (idx, cost) => `Route #${String(idx)} · IDF Cost ${cost}`,
    conceptsIndexHeading: "Concepts & Topics",
    pillarConcepts: "Ideas & Concepts",
    pillarQuestions: "Questions & Inquiries",
    pillarBridges: "Halacha & Bridges",
    pillarLineage: "Lineage & Expounders",
    pillarExplore: "Explore & Graph",
    biureiMusagimHeading: "Biurei Musagim — Concept Primers",
    dynasticLineageHeading: "Who-is-Who: Peshischa · Kotzk · Sochatchov Dynastic Lineage",
    subtabPrimers: "Concept Primers",
    subtabDynasty: "Dynasty Map",
    topicsPillarsNavAria: "Topics categories",
    topicsChildTabsNavAria: "Section views",
    riverCalendarBridgeTag: "Parsha ↔ Moed Bridge",
    riverYearsUnit: "years",
    riverEraSochatchov: "Sochatchov (עת״ר–תער״ד)",
    riverEraLodz: "Wartime Łódź (תער״ה–תער״ח)",
    riverEraOtwock: "Otwock (עטר״ת–תרפ״ו)",
    riverLegendSelfRef: "Explicit Self-Reference",
    riverLegendEvolution: "Cross-Year Evolution / Calendar Bridge",
    riverSvgAria: (title) => `Chronological river for ${title}`,
    riverLoadingHint: "Loading cross-year comparative matrix...",
    riverEmptyHint: "No cross-year discourse groups match your filter.",
    matrixFacetCatalyst: "Opening Catalyst",
    matrixFacetKushya: "Kushya (Question)",
    matrixFacetYesod: "Core Yesod",
    matrixFacetAvodah: "Avodah Shift",
    matrixFacetCitations: "Shared vs. Unique Citations",
    matrixSharedCitations: "Shared",
    matrixUniqueCitations: "Unique to this year",
    matrixMobileYearTabsAria: "Select year to inspect",
    moreYearsOnSourceBadge: (n) => `More years on this source (${String(n)})`,
    moreYearsOnSourceTitle:
      "Open the Cross-Year Comparative Matrix for this discourse",
    liturgyCategoryHe: "סידור ופיוט",
    liturgyCategoryEn: "Liturgy & Piyyut",
    stanceAgrees: "Agrees",
    stanceExpands: "Expands",
    stanceDisagrees: "Disagrees",
    stanceParallel: "Parallel Reading",
    supercommentaryOnPrefix: (base) => `Supercommentary on ${base}`,
    disputationToggleBtn: "2-Column Disputation",
    disputationListBtn: "List View",
    disputationViewTitle: "2-Column Disputation Comparison",
    disputationSmHeading: "Shem MiShmuel's View",
    disputationContrastHeading: "Contrasting View",
    disputedPhrasePrefix: "Point of Divergence:",
    girsaKindIntentional: "Intentional Drush Reframe",
    girsaKindAlternative: "Alternative Source Girsa",
    girsaKindMemory: "Quoted from Memory",
    girsaKindExact: "Exact Quote",
    girsaProvBlind: "Blind-Verified",
    girsaProvHeuristic: "Client Heuristic",
    corrSectionAria: "Interactive Discourse Correspondences",
    corrKindHalacha: "Halacha ⇄ Chassidus",
    corrKindMashal: "Mashal ⇄ Nimshal",
    corrHalachaColumn: "Halacha Principle",
    corrChassidusColumn: "Chassidic Translation",
    corrMashalColumn: "Mashal (Parable)",
    corrNimshalColumn: "Nimshal (Application)",
    corrProvenanceVerified: "Blind-Verified",
    corrProvenanceStructural: "Structural Map",
    corrClickHint:
      "Hover or click a row to highlight both sides and pulse the proving segment in the Makor",
    implicitAllusionBadge: "Implicit Allusion",
    sciteFilterAll: "All Intents",
    sciteFilterLiturgyOnly: "Liturgy & Piyyut Only",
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

export const STREAM_LABELS_HE: Readonly<Record<string, string>> = lexicon.taxonomy.stream_labels_he;

export const STREAM_LABELS_EN: Readonly<Record<string, string>> = lexicon.taxonomy.stream_labels_en;

export const COURT_LABELS_HE: Readonly<Record<string, string>> = lexicon.taxonomy.court_labels_he;

export const COURT_LABELS_EN: Readonly<Record<string, string>> = lexicon.taxonomy.court_labels_en;

export const ERA_LABELS_HE: Readonly<Record<string, string>> = {
  pre_wwi_sochatchov: "לפני מלה״ע א׳ – סוכטשוב (עת״ר–תער״ד)",
  wwi_refugee_lodz: "שנות המלחמה והגלות ללודז׳ (תער״ה–תער״ח)",
  wwi_lodz_warsaw: "שנות המלחמה והגלות ללודז׳ (תער״ה–תער״ח)",
  post_wwi_poland_otwock: "לאחר המלחמה – פולין ואוטבוצק (עטר״ת–תרפ״ו)",
  post_wwi_poland: "לאחר המלחמה – פולין ואוטבוצק (עטר״ת–תרפ״ו)",
};

export const ERA_LABELS_EN: Readonly<Record<string, string>> = {
  pre_wwi_sochatchov: "Pre-WWI Sochatchov (עת״ר–תער״ד)",
  wwi_refugee_lodz: "WWI Exile in Łódź (תער״ה–תער״ח)",
  wwi_lodz_warsaw: "WWI Exile in Łódź (תער״ה–תער״ח)",
  post_wwi_poland_otwock: "Post-WWI Poland & Otwock (עטר״ת–תרפ״ו)",
  post_wwi_poland: "Post-WWI Poland & Otwock (עטר״ת–תרפ״ו)",
};

export const HISTORICAL_NOTES_EN: Readonly<Record<number, string>> = {
  5670: "עת״ר (1910): Passing of his father the Avnei Nezer and start of his leadership in Sochatchov.",
  5671: "תער״א (1910–1911): First full year leading the court and yeshiva in Sochatchov.",
  5672: "תער״ב (1911–1912): Flourishing pre-war Sochatchov yeshiva years.",
  5673: "תער״ג (1912–1913): Deepening Kotzk and Sochatchov foundations across Torah and Moadim.",
  5674: "תער״ד (1913–1914): Final tranquil year in Sochatchov prior to World War I.",
  5675: "תער״ה (1914–1915): Outbreak of WWI; front lines cross Sochatchov and exile to Łódź.",
  5676: "תער״ו (1915–1916): Height of WWI in Łódź — strengthening inner faith amid concealment.",
  5677: "עזר״ת (1916–1917): Wartime hardship in Poland — refining sparks of holiness through adversity.",
  5678: "תער״ח (1917–1918): Final year of WWI and awakening of redemptive hope.",
  5679: "עטר״ת (1918–1919): Post-war reconstruction of Torah life in Poland.",
  5680: "תר״פ (1919–1920): Re-establishment of the court and expansion of halachic-Chassidic discourses.",
  5681: "תרפ״א (1920–1921): Comprehensive cycles built upon Avnei Nezer halachic principles.",
  5682: "תרפ״ב (1921–1922): Luminous elder years — crisp synthesis of exile and redemption.",
  5683: "תרפ״ג (1922–1923): Distilled return to foundational Midrashim of וישב and שבת חנוכה.",
  5684: "תרפ״ד (1923–1924): Expansive discourses on the inner dimension of Hallel and Hoda'ah.",
  5685: "תרפ״ה (1924–1925): Among the final years prior to the author's passing in טבת תרפ״ו.",
  5686: "תרפ״ו (1925–1926): Final year of the author's life.",
};

export const SECTION_LABELS_HE: Readonly<Record<string, string>> = {
  introduction: "הקדמה",
  bereishis: "פרשת בראשית",
  noach: "פרשת נח",
  "lech-lecha": "פרשת לך לך",
  vayera: "פרשת וירא",
  "chayei-sara": "פרשת חיי שרה",
  toldos: "פרשת תולדות",
  vayetzei: "פרשת ויצא",
  vayishlach: "פרשת וישלח",
  vayeshev: "פרשת וישב",
  miketz: "פרשת מקץ",
  vayigash: "פרשת ויגש",
  vayechi: "פרשת ויחי",
  shemos: "פרשת שמות",
  vaera: "פרשת וארא",
  bo: "פרשת בא",
  beshalach: "פרשת בשלח",
  yisro: "פרשת יתרו",
  mishpatim: "פרשת משפטים",
  terumah: "פרשת תרומה",
  tetzaveh: "פרשת תצוה",
  "ki-sisa": "פרשת כי תשא",
  vayakhel: "פרשת ויקהל",
  pekudei: "פרשת פקודי",
  vayikra: "פרשת ויקרא",
  tzav: "פרשת צו",
  shemini: "פרשת שמיני",
  tazria: "פרשת תזריע",
  metzora: "פרשת מצורע",
  "acharei-mos": "פרשת אחרי מות",
  kedoshim: "פרשת קדושים",
  emor: "פרשת אמור",
  behar: "פרשת בהר",
  bechukosai: "פרשת בחוקותי",
  bamidbar: "פרשת במדבר",
  nasso: "פרשת נשא",
  behaalotecha: "פרשת בהעלותך",
  shelach: "פרשת שלח",
  korach: "פרשת קרח",
  chukas: "פרשת חוקת",
  balak: "פרשת בלק",
  pinchas: "פרשת פנחס",
  matos: "פרשת מטות",
  masei: "פרשת מסעי",
  devarim: "פרשת דברים",
  vaeschanan: "פרשת ואתחנן",
  eikev: "פרשת עקב",
  reeh: "פרשת ראה",
  shoftim: "פרשת שופטים",
  "ki-seitzei": "פרשת כי תצא",
  "ki-savo": "פרשת כי תבוא",
  nitzavim: "פרשת נצבים",
  vayeilech: "פרשת וילך",
  haazinu: "פרשת האזינו",
  "vezos-haberachah": "פרשת וזאת הברכה",
  likutim: "ליקוטים",
  "erev-rosh-hashanah": "ערב ראש השנה",
  "rosh-hashanah": "ראש השנה",
  "shabbat-shuvah": "שבת שובה",
  "yom-kippur": "יום כיפור",
  sukkot: "סוכות",
  "shabbat-chol-hamoed-sukkot": "שבת חול המועד סוכות",
  "hoshana-rabbah": "הושענא רבה",
  "shemini-atzeret": "שמיני עצרת ושמחת תורה",
  chanukah: "חנוכה",
  purim: "פורים",
  pesach: "פסח והגדה",
  shavuot: "שבועות",
};

export const SECTION_LABELS_EN: Readonly<Record<string, string>> = {
  ...SECTION_LABELS_HE,
  introduction: "Introduction",
  likutim: "Likutim (Addenda)",
};

export const AUTHOR_LABELS_EN: Readonly<Record<string, string>> = lexicon.taxonomy.author_labels_en;

export const OCCASION_BUCKET_LABELS_EN: Readonly<
  Record<string, { readonly label: string; readonly desc: string }>
> = {
  shabbos_chanukah: {
    label: "שבת חנוכה (וישב וחנוכה)",
    desc: "Discourses delivered when פרשת וישב coincides with שבת חנוכה.",
  },
  rosh_chodesh_tevet: {
    label: "ראש חודש טבת בחנוכה",
    desc: "ראש חודש טבת discourses & the Avnei Nezer's teachings on rectifying the winter months.",
  },
  zot_chanukah: {
    label: "זאת חנוכה (Day 8)",
    desc: "Discourses for the eighth day of חנוכה and its lasting spiritual seal.",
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
    label: "חנוכה Nights (Nights 1–8)",
    desc: "Evening discourses arranged across the eight nights of חנוכה.",
  },
  arba_parshiyos_index: {
    label: "ד׳ פרשיות (שקלים · זכור · פרה · החודש)",
    desc: "Dedicated Table of Contents axis for the Four Special Parshiyos.",
  },
};

export const CORPUS_LABELS_EN: Readonly<Record<string, string>> = lexicon.taxonomy.corpus_labels_en;

export const FACET_LABELS_HE: Readonly<Record<string, string>> = {
  yosf_and_shvatim: "יוסף הצדיק, יעקב והשבטים",
  ner_chanukah_and_yavan: "נס חנוכה, המנורה ומלכות יוון",
  shabbos_and_zmanim: "שבת, ראשי חדשים ומועדים",
  halacha_and_lomdus: "גדרי הלכה ולמדנות בחסידות",
  avodas_hashem_and_nefesh: "עבודת ה׳ וכוחות הנפש",
  metaphysics_and_briah: "סוד הבריאה והנהגת העולמות",
};

export const FACET_LABELS_EN: Readonly<Record<string, string>> = {
  yosf_and_shvatim: "Yosef, Yaakov & the Tribes",
  ner_chanukah_and_yavan: "חנוכה, Menorah & Greece",
  shabbos_and_zmanim: "שבת, ראש חודש & מועדים",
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

export const PROVIDER_LABELS: Readonly<Record<string, LocalizedPair>> = lexicon.taxonomy.provider_labels;

export const CATEGORY_LABELS: Readonly<Record<string, LocalizedPair>> = lexicon.taxonomy.category_labels;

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

/**
 * Shared localized label resolver for all `GraphNodeKind` values (zero raw
 * CamelCase enums or underscores in Shortest-Path Bridge, GraphNodeView, etc.).
 */
export function graphNodeKindLabel(dict: UiStrings, kind: string): string {
  switch (kind) {
    case "Topic":
      return dict.graphNodeKindTopic;
    case "Kushya":
      return dict.graphNodeKindKushya;
    case "Mashal":
      return dict.graphNodeKindMashal;
    case "HalachaBridge":
      return dict.graphNodeKindHalacha;
    case "Motif":
      return dict.graphNodeKindMotif;
    case "InterpretiveAngle":
      return dict.graphNodeKindAngle;
    case "CanonicalSource":
      return dict.graphNodeKindSource;
    case "Work":
      return dict.graphNodeKindWork;
    case "Author":
      return dict.graphNodeKindAuthor;
    case "ChassidicCourt":
      return dict.graphNodeKindCourt;
    case "Maamar":
      return dict.graphNodeKindMaamar;
    default:
      return kind.replace(/_/g, " ");
  }
}

function humanizeSlug(slug: string): string {
  const cleaned = slug.replace(/[-_]+/g, " ").trim();
  if (cleaned === "") return "";
  return cleaned.replace(/\b[a-z]/g, (ch) => ch.toUpperCase());
}

export const SECTION_SLUG_ALIASES: Readonly<Record<string, string>> = {
  bereshit: "bereishis",
  bereishit: "bereishis",
  "chayei-sarah": "chayei-sara",
  toldot: "toldos",
  shemot: "shemos",
  yitro: "yisro",
  "ki-tisa": "ki-sisa",
  "acharei-mot": "acharei-mos",
  bechukotai: "bechukosai",
  naso: "nasso",
  behaalotcha: "behaalotecha",
  chukat: "chukas",
  matot: "matos",
  maseei: "masei",
  vaetchanan: "vaeschanan",
  "ki-tetzei": "ki-seitzei",
  "ki-tavo": "ki-savo",
  "vezot-haberachah": "vezos-haberachah",
  "vezot-haberakhah": "vezos-haberachah",
  "shabbos-shuvah": "shabbat-shuvah",
  sukkos: "sukkot",
  "shabbos-chol-hamoed-sukkos": "shabbat-chol-hamoed-sukkot",
  "shemini-atzeres": "shemini-atzeret",
  shavuos: "shavuot",
};

const EXTRA_SECTION_LABELS_HE: Readonly<Record<string, string>> = {
  shekalim: "פרשת שקלים",
  zachor: "פרשת זכור",
  parah: "פרשת פרה",
  hachodesh: "פרשת החודש",
  "shabbat-hagadol": "שבת הגדול",
  "shabbos-hagadol": "שבת הגדול",
  "pesach-sheini": "פסח שני",
  "pesach-sheni": "פסח שני",
  "rosh-chodesh-tevet": "ראש חודש טבת",
  "rosh-chodesh-teves": "ראש חודש טבת",
  "simchat-torah": "שמחת תורה",
  "simchas-torah": "שמחת תורה",
};

export function normalizeSectionSlug(
  secId: string,
  options?: { readonly stripMaamarSuffix?: boolean | undefined },
): string {
  let cleaned = secId.trim().toLowerCase();
  if (options?.stripMaamarSuffix !== false) {
    cleaned = cleaned.replace(/[-_]5\d{3}[-_]\d+$/, "");
  }
  const dashed = cleaned.replace(/_/g, "-");
  return SECTION_SLUG_ALIASES[dashed] ?? dashed;
}

export function sectionTitleUi(lang: UiLang, secId: string, fallbackHe: string): string {
  const normId = normalizeSectionSlug(secId);
  // Always display Parsha and יום טוב names in Hebrew, even in English UI mode.
  if (normId !== "introduction" && normId !== "likutim") {
    if (fallbackHe !== "") return fallbackHe;
    const heMapped = SECTION_LABELS_HE[normId] ?? EXTRA_SECTION_LABELS_HE[normId];
    if (heMapped !== undefined && heMapped !== "") return heMapped;
  }
  if (lang === "en") {
    const mapped = SECTION_LABELS_EN[normId];
    if (mapped !== undefined && mapped !== "") return mapped;
    if (fallbackHe !== "") return fallbackHe;
    return /^[a-z0-9_-]+$/.test(normId) ? humanizeSlug(normId) : secId;
  }
  if (fallbackHe !== "") return fallbackHe;
  const heMapped = SECTION_LABELS_HE[normId] ?? EXTRA_SECTION_LABELS_HE[normId];
  if (heMapped !== undefined && heMapped !== "") return heMapped;
  const enMapped = SECTION_LABELS_EN[normId];
  if (enMapped !== undefined && enMapped !== "") return enMapped;
  return /^[a-z0-9_-]+$/.test(normId) ? humanizeSlug(normId) : secId;
}

export function eraLabelUi(lang: UiLang, eraCode: string, fallbackHe: string): string {
  if (lang === "en") return ERA_LABELS_EN[eraCode] || formatHebrewYearDisplay(fallbackHe);
  return ERA_LABELS_HE[eraCode] || formatHebrewYearDisplay(fallbackHe);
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

const PROVIDER_ID_ALIASES: Readonly<Record<string, string>> =
  lexicon.taxonomy.provider_id_aliases;

const REF_PREFIX_PROVIDER_ENTRIES: readonly (readonly [string, string])[] =
  lexicon.taxonomy.ref_prefix_providers.map(
    (pair): readonly [string, string] => [pair[0] ?? "", pair[1] ?? ""],
  );

const PROVIDER_HOST_PATTERNS: readonly (readonly [string, string])[] =
  lexicon.taxonomy.provider_host_patterns.map(
    (pair): readonly [string, string] => [pair[0] ?? "", pair[1] ?? ""],
  );

const PROVIDER_GITHUB_PATH_PREFIXES: readonly (readonly [string, string])[] =
  lexicon.taxonomy.provider_github_path_prefixes.map(
    (pair): readonly [string, string] => [pair[0] ?? "", pair[1] ?? ""],
  );

function normalizeProviderId(provider: string | null | undefined): string {
  const raw = (provider ?? "").trim().toLowerCase();
  return PROVIDER_ID_ALIASES[raw] ?? raw;
}

export function inferSourceProviderFromUrl(
  provider?: string | null,
  url?: string | null,
): string {
  const explicit = normalizeProviderId(provider);
  if (explicit !== "" && explicit !== "sefaria" && explicit !== "unavailable") {
    return explicit;
  }
  const u = (url ?? "").trim().toLowerCase();
  if (u !== "") {
    for (const [pfx, pid] of REF_PREFIX_PROVIDER_ENTRIES) {
      if (pfx !== "" && u.startsWith(pfx)) return pid;
    }
    if (u.startsWith("http://") || u.startsWith("https://")) {
      try {
        const parsed = new URL(u);
        const host = parsed.hostname.toLowerCase();
        const pathLow = parsed.pathname.toLowerCase();
        for (const [dom, pid] of PROVIDER_HOST_PATTERNS) {
          if (dom !== "" && (host === dom || host.endsWith(`.${dom}`))) {
            return pid;
          }
        }
        if (host === "github.com" || host === "raw.githubusercontent.com") {
          for (const [ghPfx, ghPid] of PROVIDER_GITHUB_PATH_PREFIXES) {
            if (ghPfx !== "" && pathLow.includes(ghPfx)) return ghPid;
          }
        }
        if (host.includes("tashma")) return "tashma";
        if (host.includes("otzaria")) return "otzaria";
      } catch {
        // Fall through to explicit || "sefaria" on malformed URLs
      }
    } else {
      for (const [dom, pid] of PROVIDER_HOST_PATTERNS) {
        if (dom !== "" && u.includes(dom)) return pid;
      }
      for (const [ghPfx, ghPid] of PROVIDER_GITHUB_PATH_PREFIXES) {
        const barePfx = ghPfx.replace(/^\/+/, "");
        if (barePfx !== "" && u.includes(barePfx)) return ghPid;
      }
      if (u.startsWith("otzaria/")) {
        return "otzaria";
      }
    }
  }
  return explicit || "sefaria";
}

export function openExternalSourceLabelUi(
  lang: UiLang,
  provider?: string | null,
  url?: string | null,
  withArrow = true,
): string {
  const dict = UI_STRINGS[lang];
  const resolved = inferSourceProviderFromUrl(provider, url);
  if (resolved === "sefaria") {
    return withArrow ? dict.openInSefaria : dict.openInSefaria.replace(/\s*↗$/, "");
  }
  const provLbl = providerLabelUi(lang, resolved);
  const full = provLbl !== "" ? dict.openInProvider(provLbl) : dict.openExternalSource;
  return withArrow ? full : full.replace(/\s*↗$/, "");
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

export function yearDisplayUi(_lang: UiLang, yrHe: string, yrNum?: number | null): string {
  const dispHe = formatHebrewYearDisplay(yrHe);
  if (dispHe !== "") return dispHe;
  if (yrNum !== undefined && yrNum !== null && yrNum !== 0) {
    return formatNumericHebrewYear(yrNum);
  }
  return "";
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

export { formatHebrewYearDisplay, formatNumericHebrewYear, formatRefUi };
