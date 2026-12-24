/**
 * Apparatus 2.0 Pure TypeScript Engine (`apparatusV2.ts`).
 *
 * Pure, zero-dependency domain logic supporting Phase 2 scholarly upgrades:
 *   1. **`liturgy` (`סידור ופיוט`)**: canonical category metadata, HE/EN labels,
 *      display order, and Chronology Tier classification across sources & graph helpers.
 *   2. **Typed `girsa_variant_kind`**: citation-level wrapper over `diyukDiff.ts`
 *      tagging `"blind_verified"` vs `"deterministic_heuristic"` badges.
 *   3. **Expounders 2.0 & Disputation Compare**: groups `expounding_sources` by
 *      stance (`agrees`, `expands`, `disagrees`, `parallel_reading`), identifies
 *      Midrash & Rashi supercommentaries (*Yefeh Toar*, *Matnos Kehunah*,
 *      *Mizrachi*, *Gur Aryeh*, *Eitz Yosef*, *Maharzu*, *Siftei Chachamim*), and
 *      builds structured 2-column Disputation pairs (`shemMiShmuelView` vs
 *      `contrastingView`) from `disagrees` expounders and `dialectical_contrast` parallels.
 *   4. **Distill-Style `Halacha <-> Chassidus` & `Mashal <-> Nimshal` Correspondences**:
 *      reads verified `correspondences[]` on a `Maamar` or `Segment` when present
 *      AND provides a deterministic structural extractor over existing
 *      `halacha_to_chassidus_bridge` parallels / mavo bridges / `mashal` segments
 *      (clearly tagged `provenance: "verified" | "structural"`).
 *   5. **Implicit-Allusion Tier-2 Filter**: classifies & filters `implicit_allusion`
 *      citations for progressive Lens `>= 3` display.
 */

import type {
  Citation,
  CitationDiyukCheck,
  ExpoundingSource,
  Maamar,
  Parallel,
  ReadingLensLevel,
  Segment,
} from "../types/corpus.ts";
import { stripNikudStr } from "../utils/format.ts";
import {
  classifyGirsaVariantKind,
  diffCitationDiyuk,
  GIRSA_VARIANT_KIND_META,
  isGirsaVariantKind,
  type DiyukDiffResult,
  type GirsaVariantClassification,
  type GirsaVariantKind,
  type GirsaVariantMeta,
  type GirsaVariantProvenance,
} from "./diyukDiff.ts";
import { inferChronologyTier, type ChronologyTier } from "./graphQuery.ts";

export {
  classifyGirsaVariantKind,
  GIRSA_VARIANT_KIND_META,
  isGirsaVariantKind,
  type GirsaVariantClassification,
  type GirsaVariantKind,
  type GirsaVariantMeta,
  type GirsaVariantProvenance,
};

/* --------------------------------------------------------------------------
   1. Canonical Source Categories & `liturgy` (`סידור ופיוט`) Metadata
   -------------------------------------------------------------------------- */

export type SourceCategoryId =
  | "tanach"
  | "mishnah_tosefta"
  | "bavli"
  | "yerushalmi"
  | "midrash_halacha"
  | "midrash_aggadah"
  | "zohar_kabbalah"
  | "liturgy"
  | "rishonim"
  | "maharal"
  | "acharonim_chassidus";

export interface SourceCategoryMeta {
  readonly id: SourceCategoryId;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly shortLabelHe: string;
  readonly order: number;
  readonly chronologyTier: ChronologyTier;
  readonly iconKey:
    | "scroll"
    | "talmud"
    | "midrash"
    | "zohar"
    | "liturgy"
    | "rishonim"
    | "maharal"
    | "chassidus";
}

export const LITURGY_CATEGORY_META: SourceCategoryMeta = {
  id: "liturgy",
  labelHe: "סידור ופיוט",
  labelEn: "Liturgy & Piyut",
  shortLabelHe: "פיוט",
  order: 75,
  chronologyTier: 4,
  iconKey: "liturgy",
};

export const CANONICAL_SOURCE_CATEGORIES: readonly SourceCategoryMeta[] = [
  {
    id: "tanach",
    labelHe: "תנ״ך",
    labelEn: "Tanakh",
    shortLabelHe: "תנ״ך",
    order: 10,
    chronologyTier: 1,
    iconKey: "scroll",
  },
  {
    id: "mishnah_tosefta",
    labelHe: "משנה ותוספתא",
    labelEn: "Mishnah & Tosefta",
    shortLabelHe: "משנה",
    order: 20,
    chronologyTier: 2,
    iconKey: "talmud",
  },
  {
    id: "bavli",
    labelHe: "תלמוד בבלי",
    labelEn: "Talmud Bavli",
    shortLabelHe: "בבלי",
    order: 30,
    chronologyTier: 2,
    iconKey: "talmud",
  },
  {
    id: "yerushalmi",
    labelHe: "תלמוד ירושלמי",
    labelEn: "Talmud Yerushalmi",
    shortLabelHe: "ירושלמי",
    order: 40,
    chronologyTier: 2,
    iconKey: "talmud",
  },
  {
    id: "midrash_halacha",
    labelHe: "מדרש הלכה",
    labelEn: "Midrash Halacha",
    shortLabelHe: "מדרש הלכה",
    order: 50,
    chronologyTier: 2,
    iconKey: "midrash",
  },
  {
    id: "midrash_aggadah",
    labelHe: "מדרש אגדה",
    labelEn: "Midrash Aggadah",
    shortLabelHe: "מדרש",
    order: 60,
    chronologyTier: 2,
    iconKey: "midrash",
  },
  {
    id: "zohar_kabbalah",
    labelHe: "זוהר וקבלה",
    labelEn: "Zohar & Kabbalah",
    shortLabelHe: "זוהר",
    order: 70,
    chronologyTier: 3,
    iconKey: "zohar",
  },
  LITURGY_CATEGORY_META,
  {
    id: "rishonim",
    labelHe: "ראשונים ופוסקים",
    labelEn: "Rishonim & Poskim",
    shortLabelHe: "ראשונים",
    order: 80,
    chronologyTier: 4,
    iconKey: "rishonim",
  },
  {
    id: "maharal",
    labelHe: "ספרי המהר״ל",
    labelEn: "Maharal of Prague",
    shortLabelHe: "מהר״ל",
    order: 90,
    chronologyTier: 5,
    iconKey: "maharal",
  },
  {
    id: "acharonim_chassidus",
    labelHe: "אחרונים וחסידות",
    labelEn: "Acharonim & Chassidus",
    shortLabelHe: "חסידות",
    order: 100,
    chronologyTier: 6,
    iconKey: "chassidus",
  },
];

const SOURCE_CATEGORY_BY_ID: ReadonlyMap<string, SourceCategoryMeta> = new Map(
  CANONICAL_SOURCE_CATEGORIES.map((c) => [c.id, c]),
);

const LITURGY_REF_RE =
  /(siddur|machzor|mahzor|haggadah|pesach haggadah|selichot|selichos|kinot|maoz tzur|al hanissim|zemirot|zemiros|yotzer|piyut|birkat hamazon|birchas hamazon|kiddush|havdalah|kabbalat shabbat|nishmat|kedushah|amidah|shemoneh esrei|סידור|מחזור|הגדה|סליחות|קינות|מעוז צור|על הניסים|זמירות|יוצרות|פיוט|תפיל[הת]|ברכת המזון|נשמת כל חי|שמונה עשרה|קבלת שבת|קידוש|הבדלה)/i;

/** Look up canonical source category metadata (handling `liturgy` and aliases). */
export function getSourceCategoryMeta(
  category: string | undefined | null,
): SourceCategoryMeta | null {
  const key = (category ?? "").trim().toLowerCase();
  if (key === "") return null;
  if (key === "chassidus_acharonim") {
    return SOURCE_CATEGORY_BY_ID.get("acharonim_chassidus") ?? null;
  }
  if (key === "piyut" || key === "siddur" || key === "tefillah") {
    return LITURGY_CATEGORY_META;
  }
  return SOURCE_CATEGORY_BY_ID.get(key) ?? null;
}

/** Return true if a citation belongs to the `liturgy` (`סידור ופיוט`) category. */
export function isLiturgyCitation(
  cit: Pick<Citation, "category" | "sefaria_ref" | "display_ref_he">,
): boolean {
  if ((cit.category ?? "").trim().toLowerCase() === "liturgy") return true;
  const text = `${cit.sefaria_ref ?? ""} ${cit.display_ref_he ?? ""}`.trim();
  return text !== "" && LITURGY_REF_RE.test(text);
}

/** Resolve Chronology Tier (`1..7`) for any citation, honoring `liturgy` as Tier 4. */
export function resolveCitationChronologyTier(
  cit: Pick<Citation, "category" | "sefaria_ref" | "display_ref_he">,
): ChronologyTier {
  if (isLiturgyCitation(cit)) return LITURGY_CATEGORY_META.chronologyTier;
  return inferChronologyTier(cit.category, cit.sefaria_ref, cit.display_ref_he);
}

/** Sort arbitrary category IDs into canonical study order (including `liturgy`). */
export function sortSourceCategories(categoryIds: readonly string[]): readonly string[] {
  return [...categoryIds].sort((a, b) => {
    const oa = getSourceCategoryMeta(a)?.order ?? 999;
    const ob = getSourceCategoryMeta(b)?.order ?? 999;
    return oa !== ob ? oa - ob : a.localeCompare(b);
  });
}

/* --------------------------------------------------------------------------
   2. Phase-2 Structural Input Types (zero collision with `types/corpus.ts`)
   -------------------------------------------------------------------------- */

export type Phase2DiyukCheck = CitationDiyukCheck & {
  readonly girsa_variant_kind?: GirsaVariantKind | (string & {}) | undefined;
};

export type ExpounderStance = "agrees" | "expands" | "disagrees" | "parallel_reading";

export type Phase2ExpoundingSource = ExpoundingSource & {
  readonly stance?: ExpounderStance | (string & {}) | undefined;
  readonly supercommentary_of?: string | undefined;
  readonly stance_note_he?: string | undefined;
  readonly disputed_phrase_he?: string | undefined;
};

export type Phase2Citation = Omit<Citation, "diyuk_check" | "expounding_sources"> & {
  readonly diyuk_check?: Phase2DiyukCheck | undefined;
  readonly expounding_sources?: readonly Phase2ExpoundingSource[] | undefined;
  readonly scite_intent?: string | undefined;
};

export type CorrespondenceKind = "halacha_chassidus" | "mashal_nimshal";

export interface RawCorrespondencePair {
  readonly source_he: string;
  readonly target_he: string;
  readonly seg_index: number;
  readonly anchor_text_he?: string | undefined;
}

export interface RawCorrespondenceCard {
  readonly kind: CorrespondenceKind | (string & {});
  readonly title_he: string;
  readonly verified_by?: string | undefined;
  readonly source_ref_he?: string | undefined;
  readonly pairs: readonly RawCorrespondencePair[];
}

export type Phase2Segment = Segment & {
  readonly correspondences?: readonly RawCorrespondenceCard[] | undefined;
};

export type Phase2Maamar = Omit<Maamar, "segments" | "citations"> & {
  readonly segments: readonly Phase2Segment[];
  readonly citations?: readonly Phase2Citation[] | undefined;
  readonly correspondences?: readonly RawCorrespondenceCard[] | undefined;
};

/* --------------------------------------------------------------------------
   3. Citation-Level `girsa_variant_kind` Wrapper
   -------------------------------------------------------------------------- */

/**
 * Classify a citation's quote-vs-source `girsa_variant_kind`, preferring any
 * blind-verified `diyuk_check.girsa_variant_kind` over a deterministic diff heuristic.
 */
export function classifyCitationGirsaVariant(
  citation: Phase2Citation,
  options?: {
    readonly diff?: DiyukDiffResult | null | undefined;
    readonly anchorIdx?: number | undefined;
    readonly pointedQuoteOverride?: string | undefined;
  },
): GirsaVariantClassification | null {
  const explicitKind = citation.diyuk_check?.girsa_variant_kind;
  const computedDiff =
    options?.diff !== undefined
      ? options.diff
      : diffCitationDiyuk(citation as Citation, {
          anchorIdx: options?.anchorIdx,
          pointedQuoteOverride: options?.pointedQuoteOverride,
        });

  const girsaNote = [
    citation.diyuk_check?.girsa_variant_note_he ?? "",
    citation.girsa_note_he ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  return classifyGirsaVariantKind(computedDiff, {
    explicitKind,
    hasVerbalDiyuk: citation.diyuk_check?.has_verbal_diyuk,
    diyukPhraseInSefaria: citation.diyuk_check?.diyuk_phrase_in_sefaria,
    usageRole: citation.usage_role,
    girsaNoteHe: girsaNote,
  });
}

/* --------------------------------------------------------------------------
   4. Expounders 2.0 (Stance Grouping, Supercommentaries & Disputation Compare)
   -------------------------------------------------------------------------- */

export interface ExpounderStanceMeta {
  readonly stance: ExpounderStance;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly tone: "teal" | "gold" | "crimson" | "neutral";
}

export const EXPOUNDER_STANCE_META: Readonly<Record<ExpounderStance, ExpounderStanceMeta>> = {
  agrees: {
    stance: "agrees",
    labelHe: "מסכים",
    labelEn: "Agrees",
    tone: "teal",
  },
  expands: {
    stance: "expands",
    labelHe: "מרחיב",
    labelEn: "Expands",
    tone: "gold",
  },
  disagrees: {
    stance: "disagrees",
    labelHe: "חולק",
    labelEn: "Disagrees",
    tone: "crimson",
  },
  parallel_reading: {
    stance: "parallel_reading",
    labelHe: "קריאה מקבילה",
    labelEn: "Parallel Reading",
    tone: "neutral",
  },
};

export type SupercommentaryFamily = "midrash" | "rashi" | "talmud" | "other";

export interface SupercommentaryInfo {
  readonly family: SupercommentaryFamily;
  readonly supercommentaryOf: string;
  readonly tagHe: string;
  readonly targetLabelHe: string;
  readonly targetLabelEn: string;
}

interface SupercommentaryPattern {
  readonly re: RegExp;
  readonly family: SupercommentaryFamily;
  readonly supercommentaryOf: string;
  readonly tagHe: string;
  readonly targetLabelHe: string;
  readonly targetLabelEn: string;
}

const SUPERCOMMENTARY_PATTERNS: readonly SupercommentaryPattern[] = [
  // Midrash Rabbah / Aggadah supercommentaries
  {
    re: /yefeh to'?ar|יפה תואר/i,
    family: "midrash",
    supercommentaryOf: "Midrash Rabbah",
    tagHe: "יפה תואר",
    targetLabelHe: "מפרשי המדרש",
    targetLabelEn: "Midrash Supercommentaries",
  },
  {
    re: /matnot kehunah|matnos kehunah|מתנות כהונה/i,
    family: "midrash",
    supercommentaryOf: "Midrash Rabbah",
    tagHe: "מתנות כהונה",
    targetLabelHe: "מפרשי המדרש",
    targetLabelEn: "Midrash Supercommentaries",
  },
  {
    re: /eitz yosef|etz yosef|עץ יוסף/i,
    family: "midrash",
    supercommentaryOf: "Midrash Rabbah",
    tagHe: "עץ יוסף",
    targetLabelHe: "מפרשי המדרש",
    targetLabelEn: "Midrash Supercommentaries",
  },
  {
    re: /maharzu|מהרז["״]ו/i,
    family: "midrash",
    supercommentaryOf: "Midrash Rabbah",
    tagHe: "מהרז״ו",
    targetLabelHe: "מפרשי המדרש",
    targetLabelEn: "Midrash Supercommentaries",
  },
  {
    re: /radal|רד["״]ל|חידושי הרד["״]ל/i,
    family: "midrash",
    supercommentaryOf: "Midrash Rabbah",
    tagHe: "רד״ל",
    targetLabelHe: "מפרשי המדרש",
    targetLabelEn: "Midrash Supercommentaries",
  },
  {
    re: /anaf yosef|ענף יוסף/i,
    family: "midrash",
    supercommentaryOf: "Midrash Rabbah",
    tagHe: "ענף יוסף",
    targetLabelHe: "מפרשי המדרש",
    targetLabelEn: "Midrash Supercommentaries",
  },
  {
    re: /yedei moshe|ידי משה/i,
    family: "midrash",
    supercommentaryOf: "Midrash Rabbah",
    tagHe: "ידי משה",
    targetLabelHe: "מפרשי המדרש",
    targetLabelEn: "Midrash Supercommentaries",
  },
  // Rashi supercommentaries
  {
    re: /mizrachi|מזרחי|הרא["״]ם/i,
    family: "rashi",
    supercommentaryOf: "Rashi",
    tagHe: "מזרחי",
    targetLabelHe: "מפרשי רש״י",
    targetLabelEn: "Rashi Supercommentaries",
  },
  {
    re: /gur aryeh|גור אריה/i,
    family: "rashi",
    supercommentaryOf: "Rashi",
    tagHe: "גור אריה",
    targetLabelHe: "מפרשי רש״י",
    targetLabelEn: "Rashi Supercommentaries",
  },
  {
    re: /siftei chachamim|שפתי חכמים/i,
    family: "rashi",
    supercommentaryOf: "Rashi",
    tagHe: "שפתי חכמים",
    targetLabelHe: "מפרשי רש״י",
    targetLabelEn: "Rashi Supercommentaries",
  },
  {
    re: /maskil ledavid|משכיל לדוד/i,
    family: "rashi",
    supercommentaryOf: "Rashi",
    tagHe: "משכיל לדוד",
    targetLabelHe: "מפרשי רש״י",
    targetLabelEn: "Rashi Supercommentaries",
  },
  {
    re: /divrei david|דברי דוד/i,
    family: "rashi",
    supercommentaryOf: "Rashi",
    tagHe: "דברי דוד",
    targetLabelHe: "מפרשי רש״י",
    targetLabelEn: "Rashi Supercommentaries",
  },
  // Talmud supercommentaries
  {
    re: /maharsha|מהרש["״]א/i,
    family: "talmud",
    supercommentaryOf: "Talmud Bavli",
    tagHe: "מהרש״א",
    targetLabelHe: "מפרשי הש״ס",
    targetLabelEn: "Talmud Supercommentaries",
  },
  {
    re: /pnei yehoshua|פני יהושע/i,
    family: "talmud",
    supercommentaryOf: "Talmud Bavli",
    tagHe: "פני יהושע",
    targetLabelHe: "מפרשי הש״ס",
    targetLabelEn: "Talmud Supercommentaries",
  },
];

/** Identify whether an expounding source is a Midrash, Rashi, or Talmud supercommentary. */
export function detectSupercommentaryInfo(
  exp: Pick<Phase2ExpoundingSource, "sefaria_ref" | "display_he" | "supercommentary_of">,
): SupercommentaryInfo | null {
  const combined = `${exp.sefaria_ref} ${exp.display_he}`.trim();
  for (const pat of SUPERCOMMENTARY_PATTERNS) {
    if (pat.re.test(combined)) {
      return {
        family: pat.family,
        supercommentaryOf: exp.supercommentary_of?.trim() || pat.supercommentaryOf,
        tagHe: pat.tagHe,
        targetLabelHe: pat.targetLabelHe,
        targetLabelEn: pat.targetLabelEn,
      };
    }
  }
  const explicitTarget = (exp.supercommentary_of ?? "").trim();
  if (explicitTarget !== "") {
    const low = explicitTarget.toLowerCase();
    const family: SupercommentaryFamily =
      low.includes("rashi") || low.includes("רש")
        ? "rashi"
        : low.includes("midrash") || low.includes("rabbah") || low.includes("מדרש")
          ? "midrash"
          : low.includes("talmud") || low.includes("bavli") || low.includes("ש״ס")
            ? "talmud"
            : "other";
    const firstWord = exp.display_he.split(/[,:]/)[0]?.trim() || explicitTarget;
    return {
      family,
      supercommentaryOf: explicitTarget,
      tagHe: firstWord,
      targetLabelHe:
        family === "rashi"
          ? "מפרשי רש״י"
          : family === "midrash"
            ? "מפרשי המדרש"
            : family === "talmud"
              ? "מפרשי הש״ס"
              : `מפרש על ${explicitTarget}`,
      targetLabelEn:
        family === "rashi"
          ? "Rashi Supercommentaries"
          : family === "midrash"
            ? "Midrash Supercommentaries"
            : family === "talmud"
              ? "Talmud Supercommentaries"
              : `Supercommentary on ${explicitTarget}`,
    };
  }
  return null;
}

const VALID_STANCES: ReadonlySet<string> = new Set([
  "agrees",
  "expands",
  "disagrees",
  "parallel_reading",
]);

const DISAGREE_NOTE_RE = /(?:חולק|חלוק|בניגוד|בכיוון מנוגד|שלא כדברי|מפרש אחרת|דוחה|משיג על)/;
const EXPAND_NOTE_RE = /(?:מרחיב|מוסיף|מבאר באריכות|מפתח|ממשיך את)/;
const AGREE_NOTE_RE = /(?:מסכים|מבאר באופן דומה|כדברי|תואם|מסייע|באותו כיוון)/;

function resolveExpounderStance(exp: Phase2ExpoundingSource): {
  readonly stance: ExpounderStance;
  readonly provenance: "verified" | "inferred";
} {
  const raw = (exp.stance ?? "").trim().toLowerCase();
  if (VALID_STANCES.has(raw)) {
    return { stance: raw as ExpounderStance, provenance: "verified" };
  }
  const noteText = `${exp.stance_note_he ?? ""} ${exp.one_line_note_he}`.trim();
  if (noteText !== "") {
    if (DISAGREE_NOTE_RE.test(noteText)) {
      return { stance: "disagrees", provenance: "inferred" };
    }
    if (EXPAND_NOTE_RE.test(noteText)) {
      return { stance: "expands", provenance: "inferred" };
    }
    if (AGREE_NOTE_RE.test(noteText)) {
      return { stance: "agrees", provenance: "inferred" };
    }
  }
  return {
    stance: exp.relationship_tier === "primary_expounder" ? "expands" : "parallel_reading",
    provenance: "inferred",
  };
}

export interface NormalizedExpounderV2 {
  readonly sefariaRef: string;
  readonly displayHe: string;
  readonly sefariaUrl?: string;
  readonly relationshipTier: "primary_expounder" | "parallel_drasha";
  readonly angleLabelHe: string;
  readonly oneLineNoteHe: string;
  readonly excerptHe: string;
  readonly stance: ExpounderStance;
  readonly stanceMeta: ExpounderStanceMeta;
  readonly stanceProvenance: "verified" | "inferred";
  readonly stanceNoteHe?: string;
  readonly disputedPhraseHe?: string;
  readonly supercommentary: SupercommentaryInfo | null;
}

export interface SupercommentaryGroup {
  readonly family: SupercommentaryFamily;
  readonly targetLabelHe: string;
  readonly targetLabelEn: string;
  readonly items: readonly NormalizedExpounderV2[];
}

export interface ExpoundersV2Grouped {
  readonly items: readonly NormalizedExpounderV2[];
  readonly byStance: Readonly<Record<ExpounderStance, readonly NormalizedExpounderV2[]>>;
  readonly stanceCounts: Readonly<Record<ExpounderStance, number>>;
  readonly supercommentaryGroups: readonly SupercommentaryGroup[];
  readonly hasDisagreements: boolean;
}

/**
 * Normalize and group `expounding_sources` by stance (`agrees`, `expands`,
 * `disagrees`, `parallel_reading`) plus Midrash/Rashi supercommentary buckets.
 */
export function groupExpoundersV2(
  expounders: readonly Phase2ExpoundingSource[] | undefined,
): ExpoundersV2Grouped {
  const byStanceMut: Record<ExpounderStance, NormalizedExpounderV2[]> = {
    agrees: [],
    expands: [],
    disagrees: [],
    parallel_reading: [],
  };
  const scGroupMap = new Map<
    SupercommentaryFamily,
    { targetLabelHe: string; targetLabelEn: string; items: NormalizedExpounderV2[] }
  >();

  const items: NormalizedExpounderV2[] = [];

  for (const exp of expounders ?? []) {
    const { stance, provenance } = resolveExpounderStance(exp);
    const supercommentary = detectSupercommentaryInfo(exp);
    const norm: NormalizedExpounderV2 = {
      sefariaRef: exp.sefaria_ref,
      displayHe: exp.display_he,
      ...(exp.sefaria_url !== undefined ? { sefariaUrl: exp.sefaria_url } : {}),
      relationshipTier: exp.relationship_tier,
      angleLabelHe: exp.angle_label_he,
      oneLineNoteHe: exp.one_line_note_he,
      excerptHe: exp.excerpt_he,
      stance,
      stanceMeta: EXPOUNDER_STANCE_META[stance],
      stanceProvenance: provenance,
      ...(exp.stance_note_he !== undefined && exp.stance_note_he !== ""
        ? { stanceNoteHe: exp.stance_note_he }
        : {}),
      ...(exp.disputed_phrase_he !== undefined && exp.disputed_phrase_he !== ""
        ? { disputedPhraseHe: exp.disputed_phrase_he }
        : {}),
      supercommentary,
    };
    items.push(norm);
    byStanceMut[stance].push(norm);

    if (supercommentary !== null) {
      let bucket = scGroupMap.get(supercommentary.family);
      if (bucket === undefined) {
        bucket = {
          targetLabelHe: supercommentary.targetLabelHe,
          targetLabelEn: supercommentary.targetLabelEn,
          items: [],
        };
        scGroupMap.set(supercommentary.family, bucket);
      }
      bucket.items.push(norm);
    }
  }

  const familyOrder: readonly SupercommentaryFamily[] = ["midrash", "rashi", "talmud", "other"];
  const supercommentaryGroups: SupercommentaryGroup[] = [];
  for (const fam of familyOrder) {
    const b = scGroupMap.get(fam);
    if (b !== undefined && b.items.length > 0) {
      supercommentaryGroups.push({
        family: fam,
        targetLabelHe: b.targetLabelHe,
        targetLabelEn: b.targetLabelEn,
        items: b.items,
      });
    }
  }

  return {
    items,
    byStance: byStanceMut,
    stanceCounts: {
      agrees: byStanceMut.agrees.length,
      expands: byStanceMut.expands.length,
      disagrees: byStanceMut.disagrees.length,
      parallel_reading: byStanceMut.parallel_reading.length,
    },
    supercommentaryGroups,
    hasDisagreements: byStanceMut.disagrees.length > 0,
  };
}

export interface DisputationSideShemMiShmuel {
  readonly titleHe: string;
  readonly summaryHe: string;
  readonly excerptHe: string;
  readonly segIndex: number;
}

export interface DisputationSideContrasting {
  readonly workTitleHe: string;
  readonly authorOrStreamHe?: string;
  readonly sefariaRef?: string;
  readonly externalUrl?: string;
  readonly supercommentaryTagHe?: string;
  readonly summaryHe: string;
  readonly excerptHe: string;
}

export interface DisputationPair {
  readonly id: string;
  readonly sourceKind: "expounder_disagrees" | "dialectical_contrast_parallel";
  readonly topicLabelHe: string;
  readonly disputedPhraseHe?: string;
  readonly segIndex: number;
  readonly shemMiShmuelView: DisputationSideShemMiShmuel;
  readonly contrastingView: DisputationSideContrasting;
}

function getSegmentSnippet(maamar: Phase2Maamar | null | undefined, segIndex: number): string {
  const seg = maamar?.segments.find((s) => s.seg_index === segIndex);
  if (seg === undefined) return "";
  const raw = seg.source_raw.trim();
  if (raw.length <= 240) return raw;
  const cut = raw.lastIndexOf(" ", 240);
  return `${raw.slice(0, cut > 120 ? cut : 240).trim()}…`;
}

/**
 * Build structured 2-column Disputation pairs (`שיטת שם משמואל` vs. `שיטה חולקת`)
 * from `disagrees` expounders on a citation (or maamar) AND `dialectical_contrast` parallels.
 */
export function buildDisputationPairs(inputs: {
  readonly maamar?: Phase2Maamar | null | undefined;
  readonly citation?: Phase2Citation | null | undefined;
  readonly parallels?: readonly Parallel[] | undefined;
}): readonly DisputationPair[] {
  const pairs: DisputationPair[] = [];
  const seen = new Set<string>();
  const maamar = inputs.maamar ?? null;

  const citationsToScan: readonly Phase2Citation[] =
    inputs.citation !== undefined && inputs.citation !== null
      ? [inputs.citation]
      : (maamar?.citations ?? []);

  for (const cit of citationsToScan) {
    const grouped = groupExpoundersV2(cit.expounding_sources);
    for (let idx = 0; idx < grouped.byStance.disagrees.length; idx++) {
      const exp = grouped.byStance.disagrees[idx];
      if (exp === undefined) continue;
      const id = `disp-exp-${cit.citation_id}-${String(idx)}`;
      if (seen.has(id)) continue;
      seen.add(id);

      const segExcerpt =
        getSegmentSnippet(maamar, cit.seg_index) ||
        cit.source_anchor?.exact_text ||
        "";
      const smSummary =
        cit.biur_note_he?.trim() ||
        maamar?.mavo?.core_yesod?.statement_he.trim() ||
        cit.angle_label_he?.trim() ||
        cit.display_ref_he ||
        "";

      pairs.push({
        id,
        sourceKind: "expounder_disagrees",
        topicLabelHe: exp.angleLabelHe || cit.display_ref_he || "מחלוקת בפירוש המקור",
        ...(exp.disputedPhraseHe !== undefined
          ? { disputedPhraseHe: exp.disputedPhraseHe }
          : cit.source_anchor?.exact_text
            ? { disputedPhraseHe: cit.source_anchor.exact_text }
            : {}),
        segIndex: cit.seg_index,
        shemMiShmuelView: {
          titleHe: maamar?.title.header_he ?? "שיטת שם משמואל",
          summaryHe: smSummary,
          excerptHe: segExcerpt,
          segIndex: cit.seg_index,
        },
        contrastingView: {
          workTitleHe: exp.displayHe,
          sefariaRef: exp.sefariaRef,
          ...(exp.sefariaUrl !== undefined ? { externalUrl: exp.sefariaUrl } : {}),
          ...(exp.supercommentary !== null
            ? { supercommentaryTagHe: exp.supercommentary.tagHe }
            : {}),
          summaryHe: exp.stanceNoteHe ?? exp.oneLineNoteHe,
          excerptHe: exp.excerptHe,
        },
      });
    }
  }

  const parallelsToScan: readonly Parallel[] =
    inputs.parallels ?? (inputs.citation === undefined ? (maamar?.parallels ?? []) : []);

  for (const par of parallelsToScan) {
    if (par.relationship_type !== "dialectical_contrast") continue;
    const id = `disp-par-${par.parallel_id}`;
    if (seen.has(id)) continue;
    seen.add(id);

    const segExcerpt =
      par.dibur_hamatchil_he?.trim() || getSegmentSnippet(maamar, par.seg_index);
    const smSummary =
      maamar?.mavo?.core_yesod?.statement_he.trim() ||
      maamar?.segments.find((s) => s.seg_index === par.seg_index)?.step_he?.trim() ||
      maamar?.title.header_he ||
      "שיטת שם משמואל";
    const externalUrl = par.source_url ?? par.sefaria_url;

    pairs.push({
      id,
      sourceKind: "dialectical_contrast_parallel",
      topicLabelHe: par.dibur_hamatchil_he?.trim() || par.display_ref_he || par.target_work.sefer_he,
      segIndex: par.seg_index,
      shemMiShmuelView: {
        titleHe: maamar?.title.header_he ?? "שיטת שם משמואל",
        summaryHe: smSummary,
        excerptHe: segExcerpt,
        segIndex: par.seg_index,
      },
      contrastingView: {
        workTitleHe: par.display_ref_he || par.target_work.sefer_he,
        ...(par.target_work.author_he !== undefined
          ? { authorOrStreamHe: par.target_work.author_he }
          : par.target_work.stream_label_he !== undefined
            ? { authorOrStreamHe: par.target_work.stream_label_he }
            : {}),
        ...(par.sefaria_ref !== undefined ? { sefariaRef: par.sefaria_ref } : {}),
        ...(externalUrl !== undefined ? { externalUrl } : {}),
        summaryHe: par.one_line_note_he?.trim() || par.footnote_he?.trim() || "",
        excerptHe: par.target_excerpt_he?.trim() || "",
      },
    });
  }

  return pairs;
}

/* --------------------------------------------------------------------------
   5. Distill-Style `Halacha <-> Chassidus` & `Mashal <-> Nimshal` Correspondences
   -------------------------------------------------------------------------- */

export type CorrespondenceProvenance = "verified" | "structural";

export interface CorrespondencePairItem {
  readonly id: string;
  /** Right column clause (Halacha or Mashal). */
  readonly sourceClauseHe: string;
  /** Left column clause (Chassidus or Nimshal). */
  readonly targetClauseHe: string;
  /** Segment in the `Makor` that proves this correspondence (for scroll/pulse). */
  readonly segIndex: number;
  readonly anchorTextHe?: string;
}

export interface CorrespondenceCardModel {
  readonly id: string;
  readonly kind: CorrespondenceKind;
  readonly provenance: CorrespondenceProvenance;
  readonly provenanceLabelHe: string;
  readonly provenanceLabelEn: string;
  readonly verifiedBy?: string;
  readonly titleHe: string;
  readonly rightColumnLabelHe: string;
  readonly leftColumnLabelHe: string;
  readonly rightColumnLabelEn: string;
  readonly leftColumnLabelEn: string;
  readonly sourceRefHe?: string;
  readonly pairs: readonly CorrespondencePairItem[];
}

function getKindColumnLabels(kind: CorrespondenceKind): {
  readonly rightColumnLabelHe: string;
  readonly leftColumnLabelHe: string;
  readonly rightColumnLabelEn: string;
  readonly leftColumnLabelEn: string;
} {
  if (kind === "halacha_chassidus") {
    return {
      rightColumnLabelHe: "הלכה",
      leftColumnLabelHe: "חסידות",
      rightColumnLabelEn: "Halacha",
      leftColumnLabelEn: "Chassidus",
    };
  }
  return {
    rightColumnLabelHe: "משל",
    leftColumnLabelHe: "נמשל",
    rightColumnLabelEn: "Mashal",
    leftColumnLabelEn: "Nimshal",
  };
}

function coerceCorrespondenceKind(raw: string): CorrespondenceKind {
  return raw.trim().toLowerCase() === "mashal_nimshal"
    ? "mashal_nimshal"
    : "halacha_chassidus";
}

function trimClause(text: string, maxLen = 190): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= maxLen) return clean;
  const cut = clean.lastIndexOf(" ", maxLen);
  return `${clean.slice(0, cut > 80 ? cut : maxLen).trim()}…`;
}

const MASHAL_NIMSHAL_SPLIT_RE =
  /(?:וכמו כן|וכן הוא|וכן בענין|וכן בעניין|כן הוא|והנמשל|ובנמשל|כך גם|כך הוא|הכי נמי|כמו כן)/;

const MASHAL_INTRO_RE = /(?:משל ל|כמשל|וכמו\s|כמו ש|כעין\s|דוגמת\s)/;

function splitMashalNimshalClause(rawText: string): {
  readonly mashalHe: string;
  readonly nimshalHe: string;
} | null {
  const clean = stripNikudStr(rawText).replace(/\s+/g, " ").trim();
  if (clean.length < 24) return null;

  const match = MASHAL_NIMSHAL_SPLIT_RE.exec(clean);
  if (match !== null && match.index >= 14) {
    const leftPart = clean.slice(0, match.index).replace(/[,;:\s]+$/, "").trim();
    const rightPart = clean.slice(match.index).trim();
    if (leftPart.length >= 12 && rightPart.length >= 12) {
      return {
        mashalHe: trimClause(leftPart, 175),
        nimshalHe: trimClause(rightPart, 175),
      };
    }
  }
  return null;
}

function findBestSegIndexForHalachaBridge(maamar: Phase2Maamar): number {
  const yesodSeg = maamar.segments.find(
    (s) => s.discourse_role === "yesod" || s.discourse_role === "opening_quote",
  );
  if (yesodSeg !== undefined) return yesodSeg.seg_index;
  const nonHeader = maamar.segments.find((s) => s.discourse_role !== "year_header");
  return nonHeader?.seg_index ?? maamar.segments[0]?.seg_index ?? 1;
}

function normalizeVerifiedCorrespondenceCard(
  raw: RawCorrespondenceCard,
  id: string,
  fallbackSegIndex: number,
): CorrespondenceCardModel | null {
  const pairs: CorrespondencePairItem[] = [];
  for (let i = 0; i < raw.pairs.length; i++) {
    const p = raw.pairs[i];
    if (p === undefined) continue;
    const src = p.source_he.trim();
    const tgt = p.target_he.trim();
    if (src === "" || tgt === "") continue;
    pairs.push({
      id: `${id}-p${String(i + 1)}`,
      sourceClauseHe: src,
      targetClauseHe: tgt,
      segIndex: Number.isInteger(p.seg_index) && p.seg_index >= 1 ? p.seg_index : fallbackSegIndex,
      ...(p.anchor_text_he !== undefined && p.anchor_text_he.trim() !== ""
        ? { anchorTextHe: p.anchor_text_he.trim() }
        : {}),
    });
  }
  if (pairs.length === 0) return null;

  const kind = coerceCorrespondenceKind(raw.kind);
  const cols = getKindColumnLabels(kind);
  return {
    id,
    kind,
    provenance: "verified",
    provenanceLabelHe: "הקבלה מאומתת",
    provenanceLabelEn: "Verified Mapping",
    ...(raw.verified_by !== undefined && raw.verified_by !== ""
      ? { verifiedBy: raw.verified_by }
      : {}),
    titleHe: raw.title_he.trim() || (kind === "halacha_chassidus" ? "גשר הלכה ↔ חסידות" : "הקבלת משל ↔ נמשל"),
    ...cols,
    ...(raw.source_ref_he !== undefined && raw.source_ref_he !== ""
      ? { sourceRefHe: raw.source_ref_he }
      : {}),
    pairs,
  };
}

/**
 * Extract Distill-style `Halacha <-> Chassidus` and `Mashal <-> Nimshal`
 * interactive correspondence cards for a `Maamar`:
 *   1. Verified `correspondences[]` authored on `maamar` or its `segments` (`provenance: "verified"`).
 *   2. Deterministic structural previews extracted from existing `mavo` halacha bridges,
 *      `halacha_to_chassidus_bridge` parallels, and `mashal` segments (`provenance: "structural"`).
 */
export function extractMaamarCorrespondences(
  maamar: Phase2Maamar,
): readonly CorrespondenceCardModel[] {
  const cards: CorrespondenceCardModel[] = [];
  const verifiedKinds = new Set<CorrespondenceKind>();
  const defaultSeg = findBestSegIndexForHalachaBridge(maamar);

  // 1. Verified maamar-level & segment-level `correspondences[]`
  for (let i = 0; i < (maamar.correspondences ?? []).length; i++) {
    const raw = maamar.correspondences?.[i];
    if (raw === undefined) continue;
    const card = normalizeVerifiedCorrespondenceCard(
      raw,
      `corr-v-m-${maamar.maamar_id}-${String(i + 1)}`,
      defaultSeg,
    );
    if (card !== null) {
      cards.push(card);
      verifiedKinds.add(card.kind);
    }
  }

  for (const seg of maamar.segments) {
    for (let i = 0; i < (seg.correspondences ?? []).length; i++) {
      const raw = seg.correspondences?.[i];
      if (raw === undefined) continue;
      const card = normalizeVerifiedCorrespondenceCard(
        raw,
        `corr-v-s${String(seg.seg_index)}-${String(i + 1)}`,
        seg.seg_index,
      );
      if (card !== null) {
        cards.push(card);
        verifiedKinds.add(card.kind);
      }
    }
  }

  // 2. Deterministic structural fallback: Halacha <-> Chassidus
  if (!verifiedKinds.has("halacha_chassidus")) {
    const halachaPairs: CorrespondencePairItem[] = [];
    let primaryRefHe: string | undefined;

    const coreBridge = maamar.mavo?.core_yesod?.halacha_to_chassidus_bridge;
    if (
      coreBridge !== null &&
      coreBridge !== undefined &&
      (coreBridge.halachic_topic_he ?? "").trim() !== "" &&
      (coreBridge.conceptual_translation_he ?? "").trim() !== ""
    ) {
      primaryRefHe = coreBridge.source_ref_he?.trim() || undefined;
      halachaPairs.push({
        id: `corr-s-hc-mavo-${maamar.maamar_id}`,
        sourceClauseHe: trimClause(coreBridge.halachic_topic_he ?? ""),
        targetClauseHe: trimClause(coreBridge.conceptual_translation_he ?? ""),
        segIndex: defaultSeg,
        ...(primaryRefHe !== undefined ? { anchorTextHe: primaryRefHe } : {}),
      });
    }

    const mavoHb = maamar.mavo?.halacha_bridge;
    if (
      typeof mavoHb === "object" &&
      mavoHb !== null &&
      (mavoHb.halachic_principle_he ?? "").trim() !== "" &&
      (mavoHb.chassidic_principle_he ?? "").trim() !== ""
    ) {
      if (primaryRefHe === undefined && mavoHb.primary_ref) {
        primaryRefHe = mavoHb.primary_ref;
      }
      halachaPairs.push({
        id: `corr-s-hc-hb-${maamar.maamar_id}`,
        sourceClauseHe: trimClause(mavoHb.halachic_principle_he ?? ""),
        targetClauseHe: trimClause(mavoHb.chassidic_principle_he ?? ""),
        segIndex: defaultSeg,
        ...(mavoHb.primary_ref !== undefined ? { anchorTextHe: mavoHb.primary_ref } : {}),
      });
    }

    for (const par of maamar.parallels ?? []) {
      if (
        par.relationship_type !== "halachic_bridge" &&
        par.relationship_type !== "halacha_to_chassidus_bridge"
      ) {
        continue;
      }
      const sourceClause =
        par.display_ref_he?.trim() ||
        par.target_work.sefer_he ||
        par.dibur_hamatchil_he?.trim() ||
        "";
      const targetClause =
        par.one_line_note_he?.trim() || par.footnote_he?.trim() || "";
      if (sourceClause === "" || targetClause === "") continue;
      if (primaryRefHe === undefined && par.display_ref_he) {
        primaryRefHe = par.display_ref_he;
      }
      halachaPairs.push({
        id: `corr-s-hc-par-${par.parallel_id}`,
        sourceClauseHe: trimClause(
          par.target_excerpt_he
            ? `${sourceClause}: ${trimClause(par.target_excerpt_he, 110)}`
            : sourceClause,
        ),
        targetClauseHe: trimClause(targetClause),
        segIndex: par.seg_index,
        ...(par.dibur_hamatchil_he ? { anchorTextHe: par.dibur_hamatchil_he } : {}),
      });
    }

    if (halachaPairs.length > 0) {
      cards.push({
        id: `corr-struct-hc-${maamar.maamar_id}`,
        kind: "halacha_chassidus",
        provenance: "structural",
        provenanceLabelHe: "מיפוי מבני אוטומטי",
        provenanceLabelEn: "Structural Preview",
        titleHe:
          coreBridge?.halachic_topic_he?.trim()
            ? `גשר הלכה ↔ חסידות: ${trimClause(coreBridge.halachic_topic_he, 64)}`
            : "גשר הלכה ↔ חסידות",
        ...getKindColumnLabels("halacha_chassidus"),
        ...(primaryRefHe !== undefined ? { sourceRefHe: primaryRefHe } : {}),
        pairs: halachaPairs,
      });
    }
  }

  // 3. Deterministic structural fallback: Mashal <-> Nimshal
  if (!verifiedKinds.has("mashal_nimshal")) {
    const mashalPairs: CorrespondencePairItem[] = [];
    for (let i = 0; i < maamar.segments.length; i++) {
      const seg = maamar.segments[i];
      if (seg === undefined || seg.discourse_role === "year_header") continue;

      const isExplicitMashal = seg.discourse_role === "mashal";
      const split = splitMashalNimshalClause(seg.source_raw);

      if (isExplicitMashal && split !== null) {
        mashalPairs.push({
          id: `corr-s-mn-seg-${String(seg.seg_index)}`,
          sourceClauseHe: split.mashalHe,
          targetClauseHe: split.nimshalHe,
          segIndex: seg.seg_index,
          ...(seg.step_he ? { anchorTextHe: seg.step_he } : {}),
        });
      } else if (isExplicitMashal) {
        const nextSeg = maamar.segments[i + 1];
        const nimshalText =
          nextSeg?.step_he?.trim() ||
          (nextSeg !== undefined ? trimClause(nextSeg.source_raw, 165) : "") ||
          maamar.mavo?.core_yesod?.statement_he.trim() ||
          "";
        if (nimshalText !== "") {
          mashalPairs.push({
            id: `corr-s-mn-seg-${String(seg.seg_index)}`,
            sourceClauseHe: seg.step_he?.trim() || trimClause(seg.source_raw, 165),
            targetClauseHe: trimClause(nimshalText, 175),
            segIndex: seg.seg_index,
            ...(seg.step_he ? { anchorTextHe: seg.step_he } : {}),
          });
        }
      } else if (split !== null && MASHAL_INTRO_RE.test(split.mashalHe)) {
        mashalPairs.push({
          id: `corr-s-mn-inline-${String(seg.seg_index)}`,
          sourceClauseHe: split.mashalHe,
          targetClauseHe: split.nimshalHe,
          segIndex: seg.seg_index,
        });
      }
    }

    if (mashalPairs.length > 0) {
      cards.push({
        id: `corr-struct-mn-${maamar.maamar_id}`,
        kind: "mashal_nimshal",
        provenance: "structural",
        provenanceLabelHe: "מיפוי מבני אוטומטי",
        provenanceLabelEn: "Structural Preview",
        titleHe: "הקבלת משל ↔ נמשל",
        ...getKindColumnLabels("mashal_nimshal"),
        pairs: mashalPairs.slice(0, 5),
      });
    }
  }

  return cards;
}

/* --------------------------------------------------------------------------
   6. Implicit-Allusion Tier-2 Filter (Lens >= 3 Progressive Disclosure)
   -------------------------------------------------------------------------- */

/** Return true when a citation is an unattributed/implicit allusion (`citation_mode === "implicit_allusion"`). */
export interface ImplicitTierTestable {
  readonly citation_mode?: string | undefined;
  readonly apparatus_tier?: "makor" | "remez" | undefined;
}

export function isImplicitAllusionCitation(
  cit: ImplicitTierTestable,
): boolean {
  return cit.citation_mode === "implicit_allusion" || cit.apparatus_tier === "remez";
}

/**
 * Determine whether a citation should be highlighted/surfaced at the active
 * 5-Level Reading Lens: explicit citations appear from Lens `2` (`Makor + Tziyun`),
 * whereas `implicit_allusion` / `remez` Tier-2 allusions surface cleanly at Lens `>= 3` (`Beit Midrash`).
 */
export function shouldDisplayCitationAtLens(
  cit: ImplicitTierTestable,
  lensLevel: ReadingLensLevel,
  options?: { readonly includeImplicitAllusions?: boolean | undefined },
): boolean {
  if (lensLevel < 2) return false;
  if (!isImplicitAllusionCitation(cit)) return true;
  if (options?.includeImplicitAllusions === false) return false;
  return lensLevel >= 3;
}

export interface PartitionedCitations<T extends ImplicitTierTestable> {
  readonly primaryCitations: readonly T[];
  readonly implicitAllusions: readonly T[];
  readonly visibleCitations: readonly T[];
}

/** Partition citations into explicit Tier-1 citations and Tier-2 `implicit_allusion` / `remez` citations for a given lens. */
export function partitionCitationsByImplicitTier<T extends ImplicitTierTestable>(
  citations: readonly T[],
  lensLevel: ReadingLensLevel,
  options?: { readonly includeImplicitAllusions?: boolean | undefined },
): PartitionedCitations<T> {
  const primaryCitations: T[] = [];
  const implicitAllusions: T[] = [];
  for (const cit of citations) {
    if (isImplicitAllusionCitation(cit)) {
      implicitAllusions.push(cit);
    } else {
      primaryCitations.push(cit);
    }
  }
  const visibleCitations = citations.filter((c) =>
    shouldDisplayCitationAtLens(c, lensLevel, options),
  );
  return {
    primaryCitations,
    implicitAllusions,
    visibleCitations,
  };
}
