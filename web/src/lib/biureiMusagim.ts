/**
 * Pure TypeScript engine for Curated *Biurei Musagim* (Kabbalistic, Chassidic,
 * Lomdic, Avodah, and Machshavah concept primers).
 */

import { stripHebrewDiacritics, foldFinalHebrewLetters } from "./diyukDiff.ts";

export type MusagDomain = "kabbalah" | "chassidus" | "lomdus" | "avodah" | "machshavah";

export interface MusagRootSource {
  readonly sefaria_ref: string;
  readonly display_ref_he: string;
  readonly work_he: string;
  readonly work_en: string;
  readonly note_he: string;
  readonly note_en: string;
  readonly verified_in_sqlite: boolean;
  readonly chronology_tier: number;
}

export interface MusagCorpusOccurrence {
  readonly maamar_id: string;
  readonly seg_index: number;
  readonly year_he: string;
  readonly section_id: string;
  readonly snippet_he: string;
  readonly step_he?: string;
}

export interface BiurMusagEntry {
  readonly musag_id: string;
  readonly term_he: string;
  readonly term_pointed_he: string;
  readonly translit_en: string;
  readonly title_en: string;
  readonly domain: MusagDomain;
  readonly difficulty?: "intro" | "intermediate" | "deep";
  readonly aliases_he: readonly string[];
  readonly plain_intuition_he: string;
  readonly plain_intuition_en: string;
  readonly analogy_he?: string;
  readonly analogy_en?: string;
  readonly sochatchov_angle_he: string;
  readonly sochatchov_angle_en: string;
  readonly root_sources: readonly MusagRootSource[];
  readonly related_musag_ids: readonly string[];
  readonly corpus_count: number;
  readonly corpus_occurrences: readonly MusagCorpusOccurrence[];
}

export interface BiureiMusagimDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly stats: {
    readonly total_musagim: number;
    readonly total_root_sources: number;
    readonly verified_root_sources: number;
    readonly total_corpus_occurrences: number;
    readonly domains: Readonly<Record<string, number>>;
  };
  readonly musagim: readonly BiurMusagEntry[];
}

export const MUSAG_DOMAIN_META: Readonly<
  Record<MusagDomain, { readonly labelHe: string; readonly labelEn: string }>
> = {
  kabbalah: { labelHe: "קבלה", labelEn: "Kabbalah" },
  chassidus: { labelHe: "חסידות", labelEn: "Chassidus" },
  lomdus: { labelHe: "למדנות והלכה", labelEn: "Lomdus & Halacha" },
  avodah: { labelHe: "עבודת ה׳", labelEn: "Avodah" },
  machshavah: { labelHe: "מחשבה ומהר״ל", labelEn: "Jewish Thought" },
};

function normalizeMusagKey(raw: string): string {
  return foldFinalHebrewLetters(
    stripHebrewDiacritics(raw)
      .replace(/[^\u05D0-\u05EA\s]/g, "")
      .replace(/\s+/g, " ")
      .trim(),
  );
}

/**
 * Match a list of proclitic-stripped Hebrew lookup candidates against curated
 * *Biurei Musagim* entries (exact term, alias, or primary word of a compound term).
 */
export function findMusagForCandidates(
  doc: BiureiMusagimDocument | null | undefined,
  candidates: readonly string[],
): BiurMusagEntry | null {
  if (doc === null || doc === undefined || candidates.length === 0) return null;
  const candSet = new Set<string>();
  for (const c of candidates) {
    const norm = normalizeMusagKey(c);
    if (norm.length >= 2) candSet.add(norm);
  }
  if (candSet.size === 0) return null;

  // Pass 1: exact match on term_he or any alias
  for (const entry of doc.musagim) {
    const names = [entry.term_he, ...entry.aliases_he];
    for (const nm of names) {
      if (candSet.has(normalizeMusagKey(nm))) {
        return entry;
      }
    }
  }

  // Pass 2: match on a distinctive single word (>= 4 letters) inside a compound term
  for (const entry of doc.musagim) {
    const words = normalizeMusagKey(entry.term_he).split(" ");
    if (words.length >= 2) {
      for (const w of words) {
        if (w.length >= 4 && candSet.has(w)) {
          return entry;
        }
      }
    }
  }
  return null;
}

/** Filter curated *Biurei Musagim* entries by domain and optional Hebrew/English query. */
export function filterMusagim(
  doc: BiureiMusagimDocument | null | undefined,
  query: string,
  domain: MusagDomain | "all" = "all",
): readonly BiurMusagEntry[] {
  if (doc === null || doc === undefined) return [];
  const qRaw = query.trim().toLowerCase();
  const qHe = normalizeMusagKey(query);
  return doc.musagim.filter((entry) => {
    if (domain !== "all" && entry.domain !== domain) return false;
    if (qRaw === "") return true;
    if (
      entry.translit_en.toLowerCase().includes(qRaw) ||
      entry.title_en.toLowerCase().includes(qRaw) ||
      entry.plain_intuition_en.toLowerCase().includes(qRaw) ||
      entry.sochatchov_angle_en.toLowerCase().includes(qRaw)
    ) {
      return true;
    }
    if (qHe !== "") {
      const hayHe = normalizeMusagKey(
        `${entry.term_he} ${entry.aliases_he.join(" ")} ${entry.plain_intuition_he} ${entry.sochatchov_angle_he}`,
      );
      if (hayHe.includes(qHe)) return true;
    }
    return false;
  });
}

export type HistoricalEraId = "pre_wwi_sochatchov" | "wwi_refugee_lodz" | "post_wwi_poland_otwock";

export interface EraContextCard {
  readonly era_id: HistoricalEraId;
  readonly year_range_he: string;
  readonly year_range_ce: string;
  readonly location_he: string;
  readonly location_en: string;
  readonly title_he: string;
  readonly title_en: string;
  readonly historical_context_he: string;
  readonly historical_context_en: string;
  readonly intellectual_shift_he: string;
  readonly intellectual_shift_en: string;
  readonly maamar_count: number;
}

export interface YearMilestone {
  readonly year_numeric: number;
  readonly year_he: string;
  readonly year_ce: number;
  readonly era_id: HistoricalEraId;
  readonly location_he: string;
  readonly location_en: string;
  readonly headline_he: string;
  readonly headline_en: string;
  readonly summary_he: string;
  readonly summary_en: string;
  readonly maamar_count: number;
}

export interface DynastyMasterNode {
  readonly master_id: string;
  readonly name_he: string;
  readonly name_en: string;
  readonly title_he: string;
  readonly title_en: string;
  readonly court_id: string;
  readonly era_years: string;
  readonly death_year_ce?: number;
  readonly chronology_tier: number;
  readonly generation_col: number;
  readonly parent_master_ids: readonly string[];
  readonly key_works_he: readonly string[];
  readonly sefaria_topic_slug: string;
  readonly bio_short_he: string;
  readonly bio_short_en: string;
  readonly corpus_citation_count: number;
  readonly corpus_parallel_count: number;
  readonly sample_maamar_ids: readonly string[];
}

export interface OralTraditionNote {
  readonly note_id: string;
  readonly reliability: "oral_tradition";
  readonly master_id: string;
  readonly master_he: string;
  readonly master_en: string;
  readonly title_he: string;
  readonly title_en: string;
  readonly summary_he: string;
  readonly summary_en: string;
  readonly printed_source_he: string;
  readonly printed_source_en: string;
  readonly printed_year_ce: number;
  readonly license_basis: "public_domain_pre_1932" | "open_licensed";
  readonly related_era_ids: readonly HistoricalEraId[];
  readonly related_section_ids: readonly string[];
  readonly related_maamar_ids: readonly string[];
}

export interface EraAndLineageDocument {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly copyright_cutoff_year: 1932;
  readonly eras: readonly EraContextCard[];
  readonly year_milestones: readonly YearMilestone[];
  readonly masters: readonly DynastyMasterNode[];
  readonly oral_traditions: readonly OralTraditionNote[];
  readonly stats: {
    readonly total_eras: number;
    readonly total_milestones: number;
    readonly total_masters: number;
    readonly total_oral_traditions: number;
    readonly total_maamarim: number;
  };
}
