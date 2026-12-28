/**
 * Core TypeScript interfaces for the Shem MiShmuel corpus JSON shards and
 * interactive reader application state.
 */

export type UiLang = "he" | "en";
export type Theme = "light" | "sepia" | "dark";
export type FontFamily = "sbl" | "david" | "frank";
export type Density = "compact" | "standard" | "spacious";
export type StudyMode = "elucidated" | "pure" | "kinyan";
export type ReadingLensLevel = 0 | 1 | 2 | 3 | 4;
export type PrintPreset = "1m" | "5m" | "30m" | "folio" | "custom";
export type TocAxis = "parsha" | "year" | "occasions" | "headers";
export type ActiveView = "reader" | "topics" | "sources" | "themes";
export type TopicSubtab =
  | "concepts"
  | "primers"
  | "questions"
  | "bridges"
  | "meshalim"
  | "lineage"
  | "dynasty"
  | "expounders"
  | "motifs"
  | "graph"
  | "river"
  | "node";

export type CompassDirection = "top" | "right" | "left" | "bottom" | "back" | "neutral";

export interface CompassHistoryEntry {
  readonly maamarId: string;
  readonly titleHe: string;
  readonly yearHe?: string;
}
export type ModalType =
  | null
  | "provenance"
  | "search"
  | "print"
  | "study"
  | "shortcuts"
  | "mistakes";
export type StudyHubTab = "bookmarks" | "notes" | "learned" | "chazarah" | "table" | "backup";
export type MistakeModalTab = "report" | "queue";

export interface SourceLicenseEntry {
  readonly provider_id: string;
  readonly name_he: string;
  readonly name_en: string;
  readonly license_summary_he: string;
  readonly license_summary_en: string;
  readonly license_url?: string;
  readonly attribution_url?: string;
  readonly item_count: number;
  readonly license_breakdown?: Readonly<Record<string, number>>;
}

export interface ManifestWork {
  readonly title_he: string;
  readonly author_he: string;
  readonly dynasty_he?: string;
  readonly years_active_he?: string;
  readonly description_he?: string;
}

export interface ManifestProvenance {
  readonly primary_source?: string;
  readonly sefaria_index_title?: string;
  readonly nikud_pipeline?: string;
  readonly license_note?: string;
  readonly ai_disclosure_he?: string;
  readonly source_licenses?: readonly SourceLicenseEntry[];
}

export interface VerificationSummary {
  readonly total_sections: number;
  readonly total_maamarim: number;
  readonly total_segments: number;
  readonly local_db_indexed_segments: number;
  readonly citations_verified_deterministic: number;
  readonly citations_verified_blind_agent: number;
  readonly citations_unconfirmed_marked: number;
  readonly parallels_verified_blind_agent: number;
  readonly parallels_tier1_iyun?: number;
  readonly parallels_tier2_ayen_od?: number;
  readonly parallels_rejected_by_verifier: number;
  readonly themes_verified_blind_agent: number;
}

export interface ManifestEntrypoints {
  readonly toc: string;
  readonly topic_index: string;
  readonly source_index: string;
  readonly themes: string;
  readonly maamar_shard_pattern: string;
  readonly audits: string;
  readonly audits_shard_pattern?: string;
  readonly audits_global?: string;
  readonly unresolved_sources: string;
  readonly beit_midrash_graph?: string;
  readonly beit_midrash_graph_pillars?: string;
  readonly collective_motifs?: string;
  readonly graph_topology?: string;
  readonly graph_details_pattern?: string;
  readonly kushya_index?: string;
  readonly sources_manifest?: string;
  readonly sources_shard_pattern?: string;
  readonly concordance_terms?: string;
  readonly cross_year_matrix?: string;
  readonly biurei_musagim?: string;
  readonly era_and_lineage?: string;
  readonly sugya_dossiers?: string;
  readonly blueprint_matches?: string;
}

export interface Manifest {
  readonly schema_version: string;
  readonly dataset_stage?: string;
  readonly generated_at?: string;
  readonly work: ManifestWork;
  readonly provenance?: ManifestProvenance;
  readonly verification_summary: VerificationSummary;
  readonly entrypoints: ManifestEntrypoints;
}

export interface TocMaamarStats {
  readonly segment_count: number;
  readonly word_count: number;
  readonly estimated_minutes: number;
  readonly citation_count: number;
  readonly parallel_count: number;
  readonly iyun_count?: number;
  readonly ayen_od_count?: number;
}

export interface TocEntry {
  readonly maamar_id: string;
  readonly sequence_in_year: number;
  readonly occasion_tags?: readonly string[];
  readonly occasion_label_he: string;
  readonly header_he: string;
  readonly dibur_hamatchil_he: string;
  readonly one_line_summary_he?: string;
  readonly sefaria_ref: string;
  readonly shard_path: string;
  readonly stats: TocMaamarStats;
  readonly theme_ids?: readonly string[];
  // Enriched fields attached when flattening `toc.json`
  readonly volume_id?: string;
  readonly volume_title_he?: string;
  readonly section_id?: string;
  readonly section_title_he?: string;
  readonly year_he?: string;
  readonly year_numeric?: number;
  readonly historical_era?: string;
  readonly era_label_he?: string;
}

export interface TocYearGroup {
  readonly year_he: string;
  readonly year_numeric: number;
  readonly historical_era?: string;
  readonly era_label_he?: string;
  readonly maamarim: readonly TocEntry[];
}

export interface TocSection {
  readonly section_id: string;
  readonly section_type?: string;
  readonly title_he: string;
  readonly sefaria_book_ref?: string;
  readonly order: number;
  readonly years: readonly TocYearGroup[];
}

export interface TocVolume {
  readonly volume_id: string;
  readonly category?: string;
  readonly title_he: string;
  readonly order: number;
  readonly sections: readonly TocSection[];
}

export interface TocChronologicalYear {
  readonly year_he: string;
  readonly year_numeric: number;
  readonly historical_era?: string;
  readonly era_label_he?: string;
  readonly historical_note_he?: string;
  readonly maamar_ids: readonly string[];
}

export interface TocSpecialOccasionEntry {
  readonly bucket_id: string;
  readonly group_category?: string;
  readonly label_he: string;
  readonly description_he?: string;
  readonly maamar_ids: readonly string[];
}

export interface TocOccasionBucket {
  readonly bucket_id: string;
  readonly label_he: string;
  readonly description_he?: string;
  readonly maamar_ids: readonly string[];
}

export interface TocDocument {
  readonly schema_version: string;
  readonly volumes: readonly TocVolume[];
  readonly chronological_years?: readonly TocChronologicalYear[];
  readonly special_occasions_index?: readonly TocSpecialOccasionEntry[];
  readonly occasion_buckets?: readonly TocOccasionBucket[];
  readonly future_sections?: readonly {
    readonly section_id: string;
    readonly title_he: string;
  }[];
}

export interface SourceAnchor {
  readonly char_start: number;
  readonly char_end: number;
  readonly exact_text: string;
  readonly excerpt_he?: string;
  readonly quote_spans?: readonly (readonly [number, number])[];
  readonly diyuk_span?: readonly [number, number];
}

export interface RasheiTevosSpan {
  readonly char_start: number;
  readonly char_end: number;
  readonly abbr: string;
  readonly expanded_he: string;
}

export interface TypoCorrectionSpan {
  readonly char_start: number;
  readonly char_end: number;
  readonly original_he: string;
  readonly suggested_he: string;
  readonly suggested_nikud?: string;
  readonly kind?: string;
  readonly note_he?: string;
  readonly detection_source?: string;
  readonly confidence?: number;
}

export interface PunctEdit {
  readonly raw_pos: number;
  readonly replace_len: number;
  readonly text: string;
}

export interface SubSegment {
  readonly sub_index: number;
  readonly raw_start: number;
  readonly raw_end: number;
  readonly step_he?: string;
}

export interface SegmentEditorial {
  readonly punct_edits?: readonly PunctEdit[];
  readonly sub_segments?: readonly SubSegment[];
}

export interface TermGloss {
  readonly phrase_he: string;
  readonly gloss_he: string;
  readonly char_start: number;
  readonly char_end: number;
}

export interface CorrespondencePair {
  readonly source_he: string;
  readonly target_he: string;
  readonly seg_index: number;
  readonly anchor_text_he?: string;
}

export interface CorrespondenceItem {
  readonly kind: "halacha_chassidus" | "mashal_nimshal" | (string & {});
  readonly title_he: string;
  readonly verified_by?: string;
  readonly source_ref_he?: string;
  readonly pairs: readonly CorrespondencePair[];
}

export interface BlueprintWordSpan {
  readonly word_range: readonly [number, number];
  readonly checksum_3cons: string;
}

export type BlueprintStageKind =
  | "opening"
  | "kushya"
  | "mashal"
  | "yesod"
  | "tirutz"
  | "avodah";

export interface BlueprintMove {
  readonly step_id: string;
  readonly seg_index: number;
  readonly move_index: number;
  readonly sub_label_he: string;
  readonly stage: BlueprintStageKind;
  readonly summary_he: string;
  readonly boundary_hash?: string;
  readonly hinge_span?: BlueprintWordSpan;
  readonly phrase_span: BlueprintWordSpan;
  readonly extent_span: BlueprintWordSpan;
  readonly resolves_step_id?: string;
  readonly role_marginals?: Readonly<Record<string, number>>;
  readonly linked_parallel_ids?: readonly string[];
  readonly linked_citation_ids?: readonly string[];
  readonly linked_self_ref_ids?: readonly string[];
  readonly sugya_dossier_ids?: readonly string[];
}

export interface Segment {
  readonly seg_index: number;
  readonly sefaria_segment_ref?: string;
  readonly discourse_role?: string;
  readonly source_raw: string;
  readonly source_nikud?: string;
  readonly rashei_tevos?: readonly RasheiTevosSpan[];
  readonly typos?: readonly TypoCorrectionSpan[];
  readonly editorial?: SegmentEditorial;
  readonly resolves_kushya_ids?: readonly string[];
  readonly step_he?: string;
  readonly kinyan_prompt_he?: string;
  readonly glosses_he?: readonly TermGloss[];
  readonly correspondences?: readonly CorrespondenceItem[];
  readonly blueprint_moves?: readonly BlueprintMove[];
  readonly biur_notes?: readonly SegmentBiurNote[];
}

export interface Kushya {
  readonly kushya_id: string;
  readonly label_he: string;
  readonly question_he: string;
  readonly raised_in_seg: number;
  readonly resolved_in_segs: readonly number[];
}

export interface OpeningAnchor {
  readonly display_ref_he?: string;
  readonly sefaria_ref?: string;
  readonly sefaria_url?: string;
  readonly focus_quote_he?: string;
}

export interface HalachaToChassidusBridge {
  readonly halachic_topic_he?: string;
  readonly conceptual_translation_he?: string;
  readonly source_ref_he?: string;
}

export interface CoreYesod {
  readonly statement_he: string;
  readonly intellectual_roots?: readonly string[];
  readonly halacha_to_chassidus_bridge?: HalachaToChassidusBridge | null;
}

export interface HalachaBridge {
  readonly summary_he?: string;
  readonly halachic_principle_he?: string;
  readonly chassidic_principle_he?: string;
  readonly primary_ref?: string;
}

export interface Mavo {
  readonly summary_he: string;
  readonly opening_anchor?: OpeningAnchor;
  readonly kushyos?: readonly Kushya[];
  readonly core_yesod?: CoreYesod;
  readonly halacha_bridge?: HalachaBridge | string | null;
  readonly avodah_takeaway_he?: string;
}

export interface CitationDiyukCheck {
  readonly has_verbal_diyuk?: boolean;
  readonly diyuk_phrase_in_sefaria?: boolean;
  readonly diyuk_phrase_he?: string;
  readonly diyuk_span?: readonly [number, number];
  readonly girsa_variant_note_he?: string;
  readonly girsa_variant_kind?:
    | "memory_paraphrase"
    | "alternative_girsa"
    | "intentional_reframe"
    | "exact_match"
    | (string & {});
}

export interface CitationChainNode {
  readonly citation_id?: string;
  readonly sefaria_ref?: string;
  readonly display_he?: string;
  readonly source_text_available?: boolean | null;
  readonly source_provider?: string | null;
  readonly unresolved_source_id?: string;
}

export interface CitationAccuracyScores {
  readonly scorer_version?: string;
  readonly composite_score?: number;
  readonly weakest_dimension?: string;
  readonly triage_tier?: string;
  readonly dimensions?: {
    readonly lexical_fidelity?: number;
    readonly relevance?: number;
    readonly topic_alignment?: number;
    readonly surrounding_context?: number;
    readonly work_authority_match?: number;
    readonly span_boundary_integrity?: number;
    readonly chain_coherence?: number;
    readonly chronological_plausibility?: number;
  };
  readonly action_flags?: readonly string[];
  readonly recommended_action?: string;
}

export interface CitationVerification {
  readonly status?: string | null;
  readonly method?: string | null;
  readonly confidence?: number | null;
  readonly audit_id?: string | null;
  readonly accuracy_scores?: CitationAccuracyScores | null;
}

export interface QuotedInWitness {
  readonly sefaria_ref: string;
  readonly display_he: string;
  readonly relationship_note_he: string;
  readonly source_text_available: boolean;
}

export interface ExpoundingSource {
  readonly sefaria_ref: string;
  readonly display_he: string;
  readonly sefaria_url?: string;
  readonly relationship_tier: "primary_expounder" | "parallel_drasha";
  readonly angle_label_he: string;
  readonly one_line_note_he: string;
  readonly excerpt_he: string;
  readonly stance?: "agrees" | "expands" | "disagrees" | "parallel_reading" | (string & {});
  readonly supercommentary_of?: string;
  readonly stance_note_he?: string;
  readonly disputed_phrase_he?: string;
}

export interface Citation {
  readonly citation_id: string;
  readonly seg_index: number;
  readonly source_anchor?: SourceAnchor;
  readonly extra_anchors?: readonly SourceAnchor[];
  readonly category?: string;
  readonly citation_mode?: string;
  readonly apparatus_tier?: "makor" | "remez";
  readonly usage_role?: string;
  readonly display_ref_he?: string;
  readonly sefaria_ref?: string;
  readonly sefaria_url?: string;
  readonly source_url?: string;
  readonly canonical_excerpt_he?: string | null;
  readonly ellipsis_tail_he?: string;
  readonly sugya_dossier_id?: string;
  readonly girsa_note_he?: string;
  readonly biur_note_he?: string;
  readonly diyuk_check?: CitationDiyukCheck;
  readonly verification?: CitationVerification | null;
  readonly source_text_available?: boolean | null;
  readonly source_provider?: string | null;
  readonly source_license?: string;
  readonly source_license_url?: string;
  readonly source_version_title?: string;
  readonly source_version_url?: string;
  readonly quote_spans?: readonly (readonly [number, number])[];
  readonly parent_citation_id?: string;
  readonly motif_id?: string;
  readonly unresolved_source_id?: string;
  readonly cited_via?: readonly CitationChainNode[];
  readonly chain_children?: readonly CitationChainNode[];
  readonly attribution_note_he?: string;
  readonly collective_witnesses?: readonly CollectiveMotifWitness[];
  readonly quoted_in_witnesses?: readonly QuotedInWitness[];
  readonly expounding_sources?: readonly ExpoundingSource[];
  readonly angle_id?: string;
  readonly angle_label_he?: string;
  readonly _num?: number;
}

export interface ParallelTargetWork {
  readonly sefer_he: string;
  readonly author_he?: string;
  readonly intellectual_stream?: string;
  readonly stream_label_he?: string;
  readonly court_id?: string;
  readonly reliability?: string;
}

export interface BlindScores {
  readonly shared_anchor: number;
  readonly conceptual_depth: number;
  readonly pedagogical_value: number;
  readonly total: number;
}

export interface ParallelVerification {
  readonly status?: string;
  readonly audit_id?: string;
  readonly blind_scores?: BlindScores;
  readonly blind_target_thesis_he?: string;
}

export interface Parallel {
  readonly parallel_id: string;
  readonly tier?: "iyun" | "ayen_od" | (string & {});
  readonly seg_index: number;
  readonly dibur_hamatchil_he?: string;
  readonly target_work: ParallelTargetWork;
  readonly display_ref_he?: string;
  readonly sefaria_ref?: string;
  readonly sefaria_url?: string;
  readonly source_url?: string;
  readonly source_provider?: string;
  readonly source_license?: string;
  readonly source_license_url?: string;
  readonly source_version_title?: string;
  readonly source_version_url?: string;
  readonly target_excerpt_he?: string;
  readonly relationship_type?: string;
  readonly footnote_he?: string;
  readonly one_line_note_he?: string;
  readonly guiding_question_he?: string;
  readonly target_maamar_id?: string;
  readonly explicit_author_self_ref?: boolean;
  readonly self_ref_cue_he?: string;
  readonly shared_anchors?: readonly string[];
  readonly scope?: ParallelScope;
  readonly rhetorical_stance?: RhetoricalStance;
  readonly stratum?: BeitMidrashStratum;
  readonly blueprint_step_ids?: readonly string[];
  readonly anchored_segs?: readonly number[];
  readonly canonical_source_ref?: string;
  readonly shared_kushya_he?: string;
  readonly divergent_terutz_he?: string;
  readonly disputed_phrase_he?: string;
  readonly era_band?: string;
  readonly self_ref_id?: string;
  readonly sugya_dossier_id?: string;
  readonly also_in_anthology?: readonly string[];
  readonly verification?: ParallelVerification;
}

export interface SelfRef {
  readonly self_ref_id: string;
  readonly seg_index: number;
  readonly source_anchor?: SourceAnchor;
  readonly cue_kind?: string;
  readonly target_unit_ref?: string;
  readonly target_maamar_id?: string;
  readonly target_seg_index?: number;
  readonly target_same_maamar?: boolean;
  readonly display_ref_he?: string;
  readonly sefaria_url?: string;
  readonly target_excerpt_he?: string;
  readonly target_summary_he?: string;
  readonly target_step_he?: string;
  readonly resolution_method?: string;
  readonly confidence?: number;
  readonly shared_source_refs?: readonly string[];
  readonly audit_id?: string;
}

export interface ThemeMembership {
  readonly theme_id: string;
  readonly centrality?: string;
  readonly distinctive_contribution_he?: string;
}

export interface Maamar {
  readonly schema_version?: string;
  readonly maamar_id: string;
  readonly volume_id: string;
  readonly section_id: string;
  readonly sequence_in_year: number;
  readonly year: {
    readonly hebrew: string;
    readonly numeric: number;
    readonly historical_era?: string;
    readonly era_label_he?: string;
  };
  readonly occasion: {
    readonly tags?: readonly string[];
    readonly label_he: string;
  };
  readonly title: {
    readonly header_he: string;
    readonly dibur_hamatchil_he: string;
    readonly subtitle_he?: string;
  };
  readonly provenance?: {
    readonly sefaria_ref?: string;
    readonly sefaria_url?: string;
    readonly source_version_title?: string;
    readonly source_chapter_ref?: string;
    readonly maamar_index_in_chapter?: number;
    readonly chapter_maamar_count?: number;
  };
  readonly mavo?: Mavo;
  readonly segments: readonly Segment[];
  readonly citations?: readonly Citation[];
  readonly parallels?: readonly Parallel[];
  readonly self_refs?: readonly SelfRef[];
  readonly theme_memberships?: readonly ThemeMembership[];
  readonly correspondences?: readonly CorrespondenceItem[];
  readonly composite_threads?: readonly CompositeSugyaThread[];
}

export interface AuditEntry {
  readonly audit_id: string;
  readonly connection_class?: string;
  readonly target_object_id?: string;
  readonly context_isolation_guarantee?: {
    readonly fresh_stateless_session?: boolean;
    readonly generator_cot_excluded?: boolean;
    readonly generator_rationale_excluded_in_stage1?: boolean;
    readonly target_text_fetched_from_local_db?: boolean;
  };
  readonly blind_inputs?: {
    readonly shem_mishmuel_ref?: string;
    readonly candidate_sefaria_ref?: string;
    readonly input_payload_sha256?: string;
  };
  readonly deterministic_checks?: {
    readonly ref_exists_in_local_sefaria_db?: boolean;
    readonly anchor_substring_exact?: boolean;
    readonly ngram_jaccard_overlap?: number;
  };
  readonly blind_agent_evaluation?: {
    readonly verifier_model_tier?: string;
    readonly independent_source_claim_he?: string;
    readonly independent_target_claim_he?: string;
    readonly blind_scores?: BlindScores;
    readonly scores?: BlindScores;
    readonly notes?: string;
  };
  readonly verdict?: string;
}

export interface UnresolvedProviderCheck {
  readonly provider: string;
  readonly query?: string;
  readonly status: string;
  readonly detail?: string;
}

export interface UnresolvedSearchLink {
  readonly provider: string;
  readonly label_he: string;
  readonly label_en: string;
  readonly url: string;
}

export interface UnresolvedCandidateLead {
  readonly provider?: string;
  readonly ref_he?: string;
  readonly ref?: string;
  readonly url?: string;
  readonly excerpt_he?: string;
  readonly excerpt_preview_he?: string;
  readonly score?: number;
  readonly overlap?: number;
}

export interface UnresolvedEntry {
  readonly unresolved_id: string;
  readonly citation_id: string;
  readonly maamar_id: string;
  readonly section_id: string;
  readonly section_title_he: string;
  readonly year_he: string;
  readonly maamar_header_he: string;
  readonly shard_path?: string;
  readonly seg_index: number;
  readonly sefaria_segment_ref?: string;
  readonly source_anchor?: SourceAnchor;
  readonly surrounding_context_he?: string;
  readonly display_ref_he?: string;
  readonly display_ref_en?: string;
  readonly source_key?: string;
  readonly requested_refs?: readonly string[];
  readonly work_title_he?: string;
  readonly locator_he?: string;
  readonly author_or_tradition_he?: string;
  readonly category?: string;
  readonly citation_mode?: string;
  readonly usage_role?: string;
  readonly step_summary_he?: string;
  readonly biur_excerpt_he?: string;
  readonly attribution_note_he?: string;
  readonly girsa_variant_note_he?: string;
  readonly diyuk_phrase_he?: string;
  readonly unavailability_reason?: string;
  readonly unavailability_detail_he?: string;
  readonly unavailability_detail_en?: string;
  readonly checked_providers?: readonly UnresolvedProviderCheck[];
  readonly candidate_leads?: readonly UnresolvedCandidateLead[];
  readonly search_links?: readonly UnresolvedSearchLink[];
  readonly resolution_status?: string;
}

export interface ThemePathwayStep {
  readonly step: number;
  readonly maamar_id: string;
  readonly section_title_he: string;
  readonly year_he: string;
  readonly pathway_role: string;
  readonly pathway_role_label_he: string;
  readonly distinctive_angle_he: string;
}

export interface ThemeExemplar {
  readonly section_id: string;
  readonly section_title_he: string;
  readonly maamar_ids: readonly string[];
}

export interface ThemeItem {
  readonly theme_id: string;
  readonly legacy_theme_ids?: readonly string[];
  readonly contrasts_with?: readonly string[];
  readonly search_aliases_he?: readonly string[];
  readonly scope_generalized?: boolean;
  readonly home_section_id?: string;
  readonly exemplars?: readonly ThemeExemplar[];
  readonly title_he: string;
  readonly core_question_he: string;
  readonly executive_synthesis_he: string;
  readonly chronological_evolution_note_he?: string;
  readonly related_topic_ids?: readonly string[];
  readonly shared_canonical_anchors?: readonly {
    readonly sefaria_ref: string;
    readonly display_ref_he: string;
  }[];
  readonly study_pathway: readonly ThemePathwayStep[];
  readonly verification?: {
    readonly status?: string;
    readonly coherence_score?: number;
    readonly audit_id?: string;
  };
}

export interface ThemesDocument {
  readonly schema_version: string;
  readonly themes: readonly ThemeItem[];
}

export interface TopicFacet {
  readonly facet_id: string;
  readonly label_he: string;
  readonly description_he?: string;
}

export interface TopicOccurrence {
  readonly maamar_id: string;
  readonly seg_indices: readonly number[];
  readonly centrality?: string;
  readonly angle_summary_he?: string;
  readonly audit_id?: string;
}

export interface TopicItem {
  readonly topic_id: string;
  readonly facet_id: string;
  readonly sub_facet_id?: string;
  readonly term_he: string;
  readonly aliases_he?: readonly string[];
  readonly glossary_definition_he: string;
  readonly related_topic_ids?: readonly string[];
  readonly occurrences: readonly TopicOccurrence[];
}

export interface TopicsDocument {
  readonly schema_version: string;
  readonly facets: readonly TopicFacet[];
  readonly topics: readonly TopicItem[];
}

export interface SourceAppearance {
  readonly maamar_id: string;
  readonly seg_index: number;
  readonly reference_kind: string;
  readonly ref_id: string;
  readonly role_in_maamar?: string;
  readonly role_label_he?: string;
  readonly year_he?: string;
  readonly section_title_he?: string;
  readonly maamar_header_he?: string;
  readonly angle_id?: string;
  readonly angle_label_he?: string;
}

export interface SourceLocus {
  readonly sefaria_ref: string;
  readonly sefaria_url?: string;
  readonly source_url?: string;
  readonly display_ref_he?: string;
  readonly sort_key?: string;
  readonly canonical_snippet_he?: string;
  readonly appearances: readonly SourceAppearance[];
  readonly source_provider?: string;
  readonly source_license?: string;
  readonly source_license_url?: string;
  readonly source_version_title?: string;
  readonly also_in_refs?: readonly string[];
}

export interface SourceBook {
  readonly book_slug: string;
  readonly title_he: string;
  readonly canonical_order: number;
  readonly loci: readonly SourceLocus[];
}

export interface SourceCorpus {
  readonly corpus_id: string;
  readonly title_he: string;
  readonly order: number;
  readonly books: readonly SourceBook[];
}

export interface SourcesDocument {
  readonly schema_version: string;
  readonly corpora: readonly SourceCorpus[];
}

export interface CollectiveMotifWitness {
  readonly sefaria_ref?: string;
  readonly display_ref_he?: string;
  readonly work_he: string;
  readonly relation_to_primary?: string;
  readonly is_primary?: boolean;
  readonly note_he?: string;
  readonly source_provider?: string;
  readonly canonical_excerpt_he?: string;
  readonly quote_spans?: readonly (readonly [number, number])[];
  readonly era_year?: number;
  readonly stream?: string;
  readonly source_url?: string;
  readonly sefaria_url?: string;
  readonly source_license?: string;
  readonly source_license_url?: string;
  readonly source_version_title?: string;
  readonly also_in_refs?: readonly string[];
}

export interface CollectiveMotifOccurrence {
  readonly maamar_id: string;
  readonly section_id: string;
  readonly section_title_he: string;
  readonly year_he: string;
  readonly year_numeric?: number;
  readonly maamar_header_he: string;
  readonly seg_index: number;
  readonly citation_id?: string;
  readonly cue_he?: string;
  readonly anchor_exact_he?: string;
}

export interface CollectiveMotif {
  readonly motif_id: string;
  readonly title_he: string;
  readonly cue_family?: string;
  readonly base_locus_ref?: string;
  readonly base_locus_he?: string;
  readonly witnesses: readonly CollectiveMotifWitness[];
  readonly occurrences: readonly CollectiveMotifOccurrence[];
}

export interface CollectiveMotifsDocument {
  readonly schema_version: string;
  readonly generated_at?: string;
  readonly summary?: {
    readonly total_motifs: number;
    readonly multi_occurrence_motifs: number;
    readonly total_occurrences: number;
    readonly total_witnesses: number;
  };
  readonly motifs: readonly CollectiveMotif[];
}

export interface ReturnTrailEntry {
  readonly maamarId: string;
  readonly segIndex: number | null;
  readonly subIndex: number | null;
  readonly titleHe: string;
}

export interface KushyaMatrixOccurrence {
  readonly maamar_id: string;
  readonly title_he: string;
  readonly parsha_id?: string;
  readonly year_he?: string;
  readonly year_num?: number;
  readonly occasion_he?: string;
  readonly seg_index: number;
  readonly kushya_excerpt_he?: string;
  readonly opening_catalyst_ref?: string;
}

export interface KushyaMatrixItem {
  readonly kushya_id: string;
  readonly label_he: string;
  readonly anchor_refs?: readonly {
    readonly sefaria_ref: string;
    readonly display_he?: string;
  }[];
  readonly question_summary_he?: string;
  readonly occurrences: readonly KushyaMatrixOccurrence[];
}

export interface HalachaBridgeGraphOccurrence {
  readonly maamar_id: string;
  readonly title_he: string;
  readonly parsha_id?: string;
  readonly year_he?: string;
  readonly seg_index: number;
  readonly source_type?: string;
  readonly synthesis_excerpt_he?: string;
  readonly citation_id?: string;
}

export interface HalachaBridgeGraphItem {
  readonly bridge_id: string;
  readonly halacha_ref?: string;
  readonly halacha_display_he?: string;
  readonly halacha_work_he?: string;
  readonly halacha_work_family?: string;
  readonly halacha_stream?: string;
  readonly occurrences: readonly HalachaBridgeGraphOccurrence[];
}

export interface RarePairOccurrence {
  readonly maamar_id: string;
  readonly title_he: string;
  readonly parsha_id?: string;
  readonly year_he?: string;
  readonly seg_index_a?: number;
  readonly seg_index_b?: number;
}

export interface RarePairBridgeItem {
  readonly bridge_id: string;
  readonly ref_a?: string;
  readonly display_a_he?: string;
  readonly ref_b?: string;
  readonly display_b_he?: string;
  readonly pair_idf_score?: number;
  readonly parashah_pmi_surprise?: number;
  readonly maamar_occurrences: readonly RarePairOccurrence[];
  readonly external_bridges?: readonly string[];
}

export interface MashalOccurrence {
  readonly maamar_id: string;
  readonly title_he: string;
  readonly parsha_id?: string;
  readonly year_he?: string;
  readonly seg_index: number;
  readonly excerpt_he?: string;
}

export interface MashalIndexItem {
  readonly mashal_id: string;
  readonly motif_key?: string;
  readonly nimshal_facet_id?: string;
  readonly title_he: string;
  readonly keywords_he?: readonly string[];
  readonly occurrences: readonly MashalOccurrence[];
}

export interface LineageTriadNode {
  readonly parallel_id?: string;
  readonly citation_id?: string;
  readonly source_text_available?: boolean;
  readonly target_sefer_he?: string;
  readonly author_he?: string;
  readonly intellectual_stream?: string;
  readonly sefaria_ref?: string;
  readonly display_ref_he?: string;
  readonly relationship_type?: string;
  readonly seg_index?: number;
  readonly one_line_note_he?: string;
}

export interface LineageTriadItem {
  readonly triad_id: string;
  readonly maamar_id: string;
  readonly title_he: string;
  readonly parsha_id?: string;
  readonly year_he?: string;
  readonly root_nodes?: readonly LineageTriadNode[];
  readonly avnei_nezer_nodes?: readonly LineageTriadNode[];
  readonly synthesis_summary_he?: string;
  readonly shared_anchors?: readonly string[];
}

export interface CitationExpounderAngleGroup {
  readonly angle_id: string;
  readonly angle_label_he: string;
  readonly sm_occurrences: readonly {
    readonly maamar_id: string;
    readonly seg_index: number;
    readonly citation_id?: string;
    readonly title_he: string;
    readonly parsha_id?: string;
    readonly year_he?: string;
  }[];
  readonly external_expounders: readonly {
    readonly sefaria_ref: string;
    readonly display_he: string;
    readonly sefaria_url?: string;
    readonly relationship_tier: "primary_expounder" | "parallel_drasha";
    readonly one_line_note_he: string;
  }[];
}

export interface CitationExpounderGraphItem {
  readonly base_ref: string;
  readonly display_he: string;
  readonly angles: readonly CitationExpounderAngleGroup[];
}

export interface LongitudinalEvolutionChain {
  readonly chain_id: string;
  readonly from_maamar_id: string;
  readonly to_maamar_id: string;
  readonly section_id: string;
  readonly from_year_he: string;
  readonly to_year_he: string;
  readonly from_year_num: number;
  readonly to_year_num: number;
  readonly shared_witnesses: readonly string[];
  readonly added_witnesses: readonly string[];
  readonly dropped_witnesses: readonly string[];
  readonly added_operators: readonly string[];
  readonly similarity_score: number;
}

export interface BeitAbbaEchoOccurrence {
  readonly maamar_id: string;
  readonly section_id?: string;
  readonly year_he?: string;
  readonly title_he?: string;
  readonly seg_index: number;
  readonly cue_he?: string;
  readonly excerpt_he?: string;
}

export interface BeitAbbaEchoItem {
  readonly cluster_id: string;
  readonly cue_summary_he: string;
  readonly shared_stems?: readonly string[];
  readonly corpus_spans_count: number;
  readonly occurrences: readonly BeitAbbaEchoOccurrence[];
}

export interface GraphStats {
  readonly maamarim_indexed: number;
  readonly kushya_clusters: number;
  readonly mashal_clusters: number;
  readonly lineage_triads_count: number;
  readonly rare_pair_bridges_count: number;
  readonly halacha_bridges_count: number;
  readonly beit_abba_clusters_count?: number;
  readonly citation_expounder_loci_count?: number;
  readonly longitudinal_chains_count?: number;
}

export interface GraphDocument {
  readonly schema_version?: string;
  readonly generated_at?: string;
  readonly stats?: GraphStats;
  readonly kushya_matrix?: readonly KushyaMatrixItem[];
  readonly halacha_bridge_graph?: readonly HalachaBridgeGraphItem[];
  readonly rare_pair_bridges?: readonly RarePairBridgeItem[];
  readonly mashal_index?: readonly MashalIndexItem[];
  readonly lineage_triads?: readonly LineageTriadItem[];
  readonly beit_abba_echoes?: readonly BeitAbbaEchoItem[];
  readonly citation_expounder_graph?: readonly CitationExpounderGraphItem[];
  readonly longitudinal_chains?: readonly LongitudinalEvolutionChain[];
}

export type GraphPillarName = "bridges" | "meshalim" | "lineage" | "expounders" | "echoes";

export interface GraphPillarShardRef {
  readonly path: string;
  readonly count: number;
}

export interface GraphPillarsManifest {
  readonly schema_version?: string;
  readonly generated_at?: string;
  readonly stats?: GraphStats;
  readonly pillars: Readonly<Partial<Record<GraphPillarName, GraphPillarShardRef>>>;
}

export interface GraphPillarShardDoc extends GraphDocument {
  readonly pillar: GraphPillarName;
}

export interface GraphTrailStop {
  readonly maamarId: string;
  readonly segIndex: number | null;
  readonly labelHe: string;
  readonly edgeLabelHe?: string;
}

export interface GraphTrailState {
  readonly titleHe: string;
  readonly stops: readonly GraphTrailStop[];
  readonly currentIndex: number;
}

export interface PinnedPaneLink {
  readonly id: string;
  readonly labelHe: string;
  readonly metaText?: string;
  readonly href: string;
}

export interface PinnedStudyPane {
  readonly id: string;
  readonly kind: "citation" | "parallel" | "selfref";
  readonly maamarId: string;
  readonly segIndex: number;
  readonly titleHe: string;
  readonly subMetaHe: string;
  readonly excerptHe: string;
  readonly noteHe?: string;
  readonly externalUrl?: string;
  readonly internalHref?: string;
  readonly parallelLinks?: readonly PinnedPaneLink[];
  readonly inSeferLinks?: readonly PinnedPaneLink[];
  readonly collapsed: boolean;
}

export interface WordLookupTarget {
  readonly rawWord: string;
  readonly pointedWord: string;
  readonly segIndex: number;
  readonly sefariaRef?: string;
  readonly left: number;
  readonly top: number;
}

export interface SharedStandoffAnnotation {
  readonly segIndex: number;
  readonly exact: string;
  readonly prefix?: string;
  readonly suffix?: string;
  readonly note?: string;
  readonly kind?: "highlight" | "question" | "yesod";
}

export interface SharedStandoffPack {
  readonly maamarId: string;
  readonly titleHe?: string;
  readonly authorLabel?: string;
  readonly items: readonly SharedStandoffAnnotation[];
}


/* --------------------------------------------------------------------------
   Print-Parity Apparatus, 3-Axis Parallel Taxonomy, SugyaDossiers & BlueprintMatches
   -------------------------------------------------------------------------- */

export type ParallelScope = "source" | "segment" | "maamar";

export type RhetoricalStance =
  | "yesod_lineage"
  | "oral_ur_source"
  | "silent_verbal_source"
  | "shared_kushya_divergent_terutz"
  | "plugta_counter_thesis"
  | "mashal_isomorphism"
  | "halachic_aggadic_bridge"
  | "longitudinal_evolution"
  | "biographical_vignette"
  | "complementary_elaboration";

export type BeitMidrashStratum =
  | "chazal_piyyut_midrash"
  | "rishonim_supercommentaries"
  | "kabbalah_zohar_lurianic"
  | "maharal_shelah_ramchal"
  | "beshtian_chabad_general"
  | "polish_pshischa_kotzk_sochatchov"
  | "internal_same_parsha_cross_year"
  | "internal_cross_parsha"
  | "downstream_reception";

export type SegmentBiurNoteKind =
  | "kiyzua_axiom"
  | "sefirotic_symbol"
  | "philosophical_term"
  | "enumerated_referent"
  | "knal_premise";

export interface SegmentBiurNote {
  readonly note_id: string;
  readonly kind: SegmentBiurNoteKind;
  readonly anchor_he: string;
  readonly explanation_he: string;
  readonly root_ref?: string;
  readonly root_display_he?: string;
  readonly musag_id?: string;
  readonly target_seg_index?: number;
}

export interface CompositeSugyaStep {
  readonly stratum: BeitMidrashStratum;
  readonly rhetorical_stance: RhetoricalStance;
  readonly display_ref_he: string;
  readonly sefaria_ref: string;
  readonly source_url?: string;
  readonly excerpt_he?: string;
  readonly note_he: string;
  readonly is_biographical_bracket?: boolean;
}

export interface CompositeSugyaThread {
  readonly thread_id: string;
  readonly seg_index: number;
  readonly blueprint_step_id?: string;
  readonly dibur_hamatchil_he: string;
  readonly title_he: string;
  readonly synthesis_he: string;
  readonly sugya_dossier_id?: string;
  readonly see_dossier_ref_he?: string;
  readonly steps: readonly CompositeSugyaStep[];
}

export interface SugyaDossierWitness {
  readonly stratum: BeitMidrashStratum;
  readonly rhetorical_stance: RhetoricalStance;
  readonly display_ref_he: string;
  readonly sefaria_ref: string;
  readonly source_url?: string;
  readonly excerpt_he?: string;
  readonly role_note_he: string;
}

export interface SugyaDossierOccurrence {
  readonly maamar_id: string;
  readonly section_id: string;
  readonly year_he: string;
  readonly seg_index: number;
  readonly dibur_hamatchil_he?: string;
  readonly local_delta_he?: string;
  readonly is_primary_note: boolean;
}

export interface SugyaDossierEntry {
  readonly dossier_id: string;
  readonly anchor_ref: string;
  readonly anchor_display_he: string;
  readonly title_he: string;
  readonly synthesis_he: string;
  readonly primary_maamar_id: string;
  readonly primary_seg_index: number;
  readonly witnesses: readonly SugyaDossierWitness[];
  readonly occurrences: readonly SugyaDossierOccurrence[];
}

export interface SugyaDossiersDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly stats: {
    readonly dossier_count: number;
    readonly total_occurrences: number;
    readonly deduplicated_occurrence_count: number;
    readonly multi_stratum_count: number;
  };
  readonly dossiers: readonly SugyaDossierEntry[];
}

export interface BlueprintStageAlignment {
  readonly stage: BlueprintStageKind;
  readonly source_step_id?: string;
  readonly target_step_id?: string;
  readonly source_summary_he: string;
  readonly target_summary_he: string;
}

export interface BlueprintMatchPair {
  readonly match_id: string;
  readonly source_maamar_id: string;
  readonly target_kind: "shem_mishmuel_maamar" | "external_discourse";
  readonly target_id: string;
  readonly target_maamar_id?: string;
  readonly target_sefaria_ref?: string;
  readonly target_display_he: string;
  readonly is_cross_parsha?: boolean;
  readonly arc_signature: string;
  readonly arc_similarity: number;
  readonly concept_similarity: number;
  readonly combined_score: number;
  readonly rhetorical_stance: RhetoricalStance;
  readonly shared_operators: readonly string[];
  readonly shared_musag_ids: readonly string[];
  readonly stage_alignments: readonly BlueprintStageAlignment[];
  readonly summary_he: string;
}

export interface BlueprintMatchesDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly stats: {
    readonly total_maamarim_indexed: number;
    readonly pair_count: number;
    readonly cross_parsha_pair_count: number;
    readonly external_piece_pair_count: number;
  };
  readonly matches: readonly BlueprintMatchPair[];
}

/* --------------------------------------------------------------------------
   Complete 21-Schema Canonical Index & Store Contracts
   -------------------------------------------------------------------------- */

export type {
  BiurMusagEntry,
  BiureiMusagimDocument,
  DynastyMasterNode,
  EraAndLineageDocument,
} from "../lib/biureiMusagim.ts";

export interface ConcordanceTermsDocument {
  readonly schema_version: string;
  readonly generated_at?: string;
  readonly stats?: Readonly<Record<string, number>>;
  readonly maamar_ids?: readonly string[];
  readonly maamarim?: readonly Readonly<Record<string, string | number>>[];
  readonly terms: Readonly<Record<string, unknown>> | readonly unknown[];
}

export interface CrossYearAnchorSchemaEntry {
  readonly sefaria_ref: string;
  readonly display_he?: string;
}

export interface CrossYearEdgeSchemaEntry {
  readonly from_maamar_id: string;
  readonly to_maamar_id: string;
  readonly relation: string;
  readonly provenance?: string;
  readonly shared_refs?: readonly string[];
  readonly note_he?: string;
  readonly confidence?: number;
}

export interface CrossYearRowSchemaEntry {
  readonly maamar_id: string;
  readonly section_id: string;
  readonly section_title_he?: string;
  readonly header_he?: string;
  readonly year_num: number;
  readonly year_he?: string;
  readonly historical_era?: string;
  readonly opening_catalyst_he?: string;
  readonly kushya_he?: string;
  readonly core_yesod_he?: string;
  readonly avodah_he?: string;
  readonly shared_anchors?: readonly CrossYearAnchorSchemaEntry[];
  readonly unique_anchors?: readonly CrossYearAnchorSchemaEntry[];
  readonly evolution_edges?: readonly CrossYearEdgeSchemaEntry[];
}

export interface CrossYearGroupSchemaEntry {
  readonly group_id: string;
  readonly title_he: string;
  readonly basis?: string;
  readonly anchor_ref?: string;
  readonly anchor_display_he?: string;
  readonly section_ids?: readonly string[];
  readonly year_span?: number;
  readonly distinct_year_count?: number;
  readonly is_calendar_bridge?: boolean;
  readonly rows: readonly CrossYearRowSchemaEntry[];
}

export interface CrossYearCalendarBridgeSchemaEntry {
  readonly bridge_id: string;
  readonly pair_key: string;
  readonly section_ids: readonly string[];
  readonly label_he: string;
  readonly group_ids?: readonly string[];
  readonly maamar_ids?: readonly string[];
  readonly shared_anchors?: readonly CrossYearAnchorSchemaEntry[];
}

export interface CrossYearMatrixStatsSchema {
  readonly total_maamarim: number;
  readonly grouped_maamarim: number;
  readonly group_count: number;
  readonly calendar_bridge_count: number;
  readonly evolution_edge_count: number;
  readonly verified_evolution_edge_count?: number;
  readonly year_min?: number;
  readonly year_max?: number;
}

export interface HistoricalEraBandSchema {
  readonly era_id: string;
  readonly label_he: string;
  readonly short_label_he: string;
  readonly start_year: number;
  readonly end_year: number;
}

export interface CrossYearMatrixDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly era_bands: readonly HistoricalEraBandSchema[];
  readonly stats: CrossYearMatrixStatsSchema;
  readonly groups: readonly CrossYearGroupSchemaEntry[];
  readonly calendar_bridges: readonly CrossYearCalendarBridgeSchemaEntry[];
  readonly maamar_to_groups: Readonly<Record<string, readonly string[]>>;
}

export interface GoldOverrideEntry {
  readonly key: string;
  readonly category: string;
  readonly pipeline: string;
  readonly list_name?: string;
  readonly action: string;
  readonly payload?: Readonly<Record<string, unknown>>;
  readonly note?: string;
  readonly provenance?: string;
}

export interface GoldOverridesDocument {
  readonly schema_version: string;
  readonly updated_at: string;
  readonly entries: readonly GoldOverrideEntry[];
}

export interface GraphDetailsMaamarCard {
  readonly maamar_id: string;
  readonly section_id: string;
  readonly header_he: string;
  readonly dibur_hamatchil_he: string;
  readonly year_he: string;
  readonly year_num: number;
  readonly historical_era: string;
  readonly occasion_he: string;
  readonly opening_anchor_ref: string;
  readonly opening_anchor_he: string;
  readonly summary_he: string;
  readonly core_yesod_he: string;
  readonly avodah_takeaway_he: string;
  readonly citation_count: number;
  readonly parallel_count: number;
  readonly kushya_count: number;
}

export interface GraphDetailsShardDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly section_id: string;
  readonly section_title_he: string;
  readonly maamar_cards: readonly GraphDetailsMaamarCard[];
  readonly halacha_bridge_graph: readonly HalachaBridgeGraphItem[];
  readonly rare_pair_bridges: readonly RarePairBridgeItem[];
  readonly mashal_index: readonly MashalIndexItem[];
  readonly lineage_triads: readonly LineageTriadItem[];
  readonly citation_expounder_graph: readonly CitationExpounderGraphItem[];
  readonly beit_abba_echoes?: readonly BeitAbbaEchoItem[];
}

export interface GraphTopologyNodeSchema {
  readonly idx: number;
  readonly id: string;
  readonly kind: number;
  readonly label_he: string;
  readonly df?: number;
  readonly year?: number;
  readonly seq?: number;
  readonly tier?: number;
  readonly stream?: string;
  readonly court?: string;
  readonly section_id?: string;
  readonly sefaria_ref?: string;
  readonly base_ref?: string;
  readonly is_halachic?: boolean;
  readonly is_ghost?: boolean;
  readonly unresolved_id?: string;
  readonly bridge_weight?: number;
}

export interface GraphTopologyEdgeSchema {
  readonly src: number;
  readonly dst: number;
  readonly kind: number;
  readonly weight?: number;
  readonly seg_index?: number;
  readonly angle_id?: string;
  readonly verified?: boolean;
}

export interface GraphTopologyDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly total_maamarim: number;
  readonly detail_sections: readonly string[];
  readonly node_kinds: readonly string[];
  readonly edge_kinds: readonly string[];
  readonly stats: Readonly<Record<string, number>>;
  readonly nodes: readonly GraphTopologyNodeSchema[];
  readonly edges: readonly GraphTopologyEdgeSchema[];
}

export interface KushyaIndexDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly stats: Readonly<Record<string, number>>;
  readonly kushya_matrix?: readonly KushyaMatrixItem[];
  readonly questions?: readonly unknown[];
}

export interface SourcesManifestCorpusMeta {
  readonly corpus_id: string;
  readonly title_he: string;
  readonly shard_path: string;
  readonly book_count: number;
  readonly locus_count: number;
  readonly appearance_count: number;
}

export interface SourcesManifestDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly total_books: number;
  readonly total_loci: number;
  readonly total_appearances: number;
  readonly corpora: readonly SourcesManifestCorpusMeta[];
}

export interface UnresolvedSourcesDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly description?: string;
  readonly summary: Readonly<Record<string, unknown>>;
  readonly entries: readonly UnresolvedEntry[];
}

export interface VerificationAuditDocument {
  readonly schema_version: string;
  readonly audits: readonly AuditEntry[];
}
