/**
 * Three-Axis Beit Midrash Parallel Taxonomy (`scope × rhetorical_stance × stratum`),
 * Band-2 Biurei HaChassidut Note Formatters, Grouped Segment Hairline Counters,
 * and Biographical / Downstream Framing Helpers.
 *
 * Pure, zero-DOM TypeScript engine (`100%` strict TS, bilingual `he`/`en`).
 */

import type {
  BeitMidrashStratum,
  Parallel,
  ParallelScope,
  RhetoricalStance,
  SegmentBiurNoteKind,
  SelfRef,
  UiLang,
} from "../types/corpus.ts";

export interface LocalizedBadgeMeta {
  readonly labelHe: string;
  readonly labelEn: string;
  readonly shortHe: string;
  readonly shortEn: string;
  readonly tone: "lineage" | "plugta" | "bridge" | "evolution" | "ur" | "bio" | "complement";
}

export const RHETORICAL_STANCE_META: Readonly<Record<RhetoricalStance, LocalizedBadgeMeta>> = {
  yesod_lineage: {
    labelHe: "שורש היסוד",
    labelEn: "Foundational Root",
    shortHe: "שורש",
    shortEn: "Root",
    tone: "lineage",
  },
  oral_ur_source: {
    labelHe: "שורש שבעל־פה (בעש״ט / פשיסחא)",
    labelEn: "Oral Ur-Source",
    shortHe: "שורש בע״פ",
    shortEn: "Oral Root",
    tone: "ur",
  },
  silent_verbal_source: {
    labelHe: "מקור מילולי שקט",
    labelEn: "Silent Verbal Borrowing",
    shortHe: "מקור שקט",
    shortEn: "Verbal Root",
    tone: "lineage",
  },
  shared_kushya_divergent_terutz: {
    labelHe: "קושיא משותפת · תירוץ שונה",
    labelEn: "Shared Kushya · Divergent Terutz",
    shortHe: "תירוץ שונה",
    shortEn: "Alt. Terutz",
    tone: "plugta",
  },
  plugta_counter_thesis: {
    labelHe: "פלוגתא רעיונית",
    labelEn: "Dialectical Counter-Thesis",
    shortHe: "פלוגתא",
    shortEn: "Plugta",
    tone: "plugta",
  },
  mashal_isomorphism: {
    labelHe: "משל ומבנה מקביל",
    labelEn: "Shared Mashal / Isomorphism",
    shortHe: "משל מקביל",
    shortEn: "Mashal",
    tone: "complement",
  },
  halachic_aggadic_bridge: {
    labelHe: "גשר הלכה–אגדה (בית אבא)",
    labelEn: "Halachic-Aggadic Bridge",
    shortHe: "גשר הלכתי",
    shortEn: "Halacha Bridge",
    tone: "bridge",
  },
  longitudinal_evolution: {
    labelHe: "התפתחות לאורך השנים",
    labelEn: "Longitudinal Evolution",
    shortHe: "התפתחות",
    shortEn: "Evolution",
    tone: "evolution",
  },
  biographical_vignette: {
    labelHe: "[תולדות ומעשה רב]",
    labelEn: "[Biographical Tradition]",
    shortHe: "[תולדות]",
    shortEn: "[Toldot]",
    tone: "bio",
  },
  complementary_elaboration: {
    labelHe: "זווית משלימה",
    labelEn: "Complementary Angle",
    shortHe: "השלמה",
    shortEn: "Complement",
    tone: "complement",
  },
};

export const STRATUM_LABELS: Readonly<
  Record<BeitMidrashStratum, { readonly he: string; readonly en: string; readonly order: number }>
> = {
  chazal_piyyut_midrash: {
    he: "חז״ל, מדרש ופיוט",
    en: "Chazal, Midrash & Piyyut",
    order: 1,
  },
  rishonim_supercommentaries: {
    he: "ראשונים ומפרשי המקרא והמדרש",
    en: "Rishonim & Supercommentaries",
    order: 2,
  },
  kabbalah_zohar_lurianic: {
    he: "זוהר וקבלת האר״י",
    en: "Zohar & Lurianic Kabbalah",
    order: 3,
  },
  maharal_shelah_ramchal: {
    he: "מהר״ל, של״ה ובעלי המחשבה",
    en: "Maharal, Shelah & Machshavah",
    order: 4,
  },
  beshtian_chabad_general: {
    he: "חסידות קלאסית (בעש״ט, תורה אור, מאור ושמש)",
    en: "Classic Chassidus",
    order: 5,
  },
  polish_pshischa_kotzk_sochatchov: {
    he: "פשיסחא–קוצק–גור–איזביצא–סוכטשוב",
    en: "Polish Beit Midrash (Pshischa–Kotzk–Sochatchov)",
    order: 6,
  },
  internal_same_parsha_cross_year: {
    he: "בתוך שם משמואל (אותה פרשה/מועד)",
    en: "Intra-Sefer (Same Parsha/Moed)",
    order: 7,
  },
  internal_cross_parsha: {
    he: "בתוך שם משמואל (פרשיות אחרות)",
    en: "Intra-Sefer (Cross-Parsha)",
    order: 8,
  },
  downstream_reception: {
    he: "המשך השיטה בדור שאחריו",
    en: "Downstream Dynasty Reception",
    order: 9,
  },
};

export const SCOPE_LABELS: Readonly<
  Record<ParallelScope, { readonly he: string; readonly en: string }>
> = {
  source: { he: "על המקור", en: "Source-Scoped" },
  segment: { he: "על האות", en: "Segment-Scoped" },
  maamar: { he: "על כלל המאמר", en: "Whole-Maamar" },
};

export const BIUR_NOTE_KIND_LABELS: Readonly<
  Record<SegmentBiurNoteKind, { readonly he: string; readonly en: string }>
> = {
  kiyzua_axiom: { he: "יסוד «כידוע»", en: "Presupposed Axiom" },
  sefirotic_symbol: { he: "סמל ספירתי", en: "Sefirotic Symbol" },
  philosophical_term: { he: "מונח מחשבתי", en: "Philosophical Term" },
  enumerated_referent: { he: "מבנה המניין", en: "Enumerated Structure" },
  knal_premise: { he: "קישור «כנ״ל»", en: "Prior Premise" },
};

/** Resolve an effective `RhetoricalStance` for a parallel (falling back deterministically to `relationship_type`). */
export function resolveParallelStance(par: Parallel): RhetoricalStance {
  if (par.rhetorical_stance !== undefined && par.rhetorical_stance in RHETORICAL_STANCE_META) {
    return par.rhetorical_stance;
  }
  if (par.target_work.reliability === "biographical_tradition") {
    return "biographical_vignette";
  }
  switch (par.relationship_type ?? "") {
    case "lineage_root":
      return "yesod_lineage";
    case "dialectical_contrast":
      return "plugta_counter_thesis";
    case "halachic_bridge":
      return "halachic_aggadic_bridge";
    case "shared_mashal":
      return "mashal_isomorphism";
    case "self_cross_reference":
      return "longitudinal_evolution";
    default:
      return "complementary_elaboration";
  }
}

export function stanceLabelUi(lang: UiLang, stance: RhetoricalStance, short = false): string {
  const meta = RHETORICAL_STANCE_META[stance];
  if (short) {
    return lang === "en" ? meta.shortEn : meta.shortHe;
  }
  return lang === "en" ? meta.labelEn : meta.labelHe;
}

export function stratumLabelUi(lang: UiLang, stratum: BeitMidrashStratum | undefined): string {
  if (stratum === undefined || !(stratum in STRATUM_LABELS)) return "";
  return lang === "en" ? STRATUM_LABELS[stratum].en : STRATUM_LABELS[stratum].he;
}

export function scopeLabelUi(lang: UiLang, scope: ParallelScope | undefined): string {
  if (scope === undefined || !(scope in SCOPE_LABELS)) return "";
  return lang === "en" ? SCOPE_LABELS[scope].en : SCOPE_LABELS[scope].he;
}

export function biurNoteKindLabelUi(lang: UiLang, kind: SegmentBiurNoteKind): string {
  const row = BIUR_NOTE_KIND_LABELS[kind];
  return lang === "en" ? row.en : row.he;
}

export interface StanceHairlineBucket {
  readonly tone: LocalizedBadgeMeta["tone"];
  readonly label: string;
  readonly count: number;
}

/**
 * Summarize a segment's parallels and intra-maamar `כנ"ל` self-refs into at most 4
 * calm grouped hairline chips (e.g. `2 שורש · 1 פלוגתא · 1 גשר הלכתי`) so the
 * segment margin never suffers from chip overload.
 */
export function summarizeSegmentStanceCounts(
  parallels: readonly Parallel[],
  selfRefs: readonly SelfRef[],
  lang: UiLang,
): readonly StanceHairlineBucket[] {
  const counts = new Map<LocalizedBadgeMeta["tone"], number>();
  for (const par of parallels) {
    const st = resolveParallelStance(par);
    const tone = RHETORICAL_STANCE_META[st].tone;
    counts.set(tone, (counts.get(tone) ?? 0) + 1);
  }
  const sameMaamarRefs = selfRefs.filter(
    (sr) => sr.cue_kind === "same_maamar" || sr.target_same_maamar === true,
  );
  if (sameMaamarRefs.length > 0) {
    counts.set("evolution", (counts.get("evolution") ?? 0) + sameMaamarRefs.length);
  }

  const order: readonly {
    readonly tone: LocalizedBadgeMeta["tone"];
    readonly he: string;
    readonly en: string;
  }[] = [
    { tone: "lineage", he: "שורש", en: "Root" },
    { tone: "ur", he: "שורש בע״פ", en: "Oral Root" },
    { tone: "plugta", he: "פלוגתא", en: "Plugta" },
    { tone: "bridge", he: "גשר הלכתי", en: "Halacha" },
    { tone: "evolution", he: "לעיל/התפתחות", en: "Internal" },
    { tone: "complement", he: "השלמה", en: "Parallel" },
    { tone: "bio", he: "[תולדות]", en: "[Toldot]" },
  ];

  const buckets: StanceHairlineBucket[] = [];
  for (const spec of order) {
    const cnt = counts.get(spec.tone) ?? 0;
    if (cnt > 0) {
      buckets.push({
        tone: spec.tone,
        label: lang === "en" ? spec.en : spec.he,
        count: cnt,
      });
    }
  }
  return buckets.slice(0, 4);
}

export interface StanceGroupedParallels {
  readonly stance: RhetoricalStance;
  readonly label: string;
  readonly tone: LocalizedBadgeMeta["tone"];
  readonly items: readonly Parallel[];
}

const STANCE_DISPLAY_ORDER: readonly RhetoricalStance[] = [
  "yesod_lineage",
  "oral_ur_source",
  "silent_verbal_source",
  "halachic_aggadic_bridge",
  "plugta_counter_thesis",
  "shared_kushya_divergent_terutz",
  "mashal_isomorphism",
  "longitudinal_evolution",
  "complementary_elaboration",
  "biographical_vignette",
];

/** Group parallels deterministically by `RhetoricalStance` in canonical scholarly reading order. */
export function groupParallelsByStance(
  parallels: readonly Parallel[],
  lang: UiLang,
): readonly StanceGroupedParallels[] {
  const byStance = new Map<RhetoricalStance, Parallel[]>();
  for (const p of parallels) {
    const st = resolveParallelStance(p);
    let bucket = byStance.get(st);
    if (bucket === undefined) {
      bucket = [];
      byStance.set(st, bucket);
    }
    bucket.push(p);
  }
  const out: StanceGroupedParallels[] = [];
  for (const st of STANCE_DISPLAY_ORDER) {
    const items = byStance.get(st);
    if (items !== undefined && items.length > 0) {
      out.push({
        stance: st,
        label: stanceLabelUi(lang, st, false),
        tone: RHETORICAL_STANCE_META[st].tone,
        items,
      });
    }
  }
  return out;
}

/** Ensure biographical vignettes (`reliability === "biographical_tradition"`) render inside editorial square brackets. */
export function formatBiographicalBracket(text: string, isBiographical: boolean): string {
  const trimmed = text.trim();
  if (!isBiographical || trimmed === "") return trimmed;
  if (trimmed.startsWith("[") && trimmed.endsWith("]")) return trimmed;
  return `[${trimmed}]`;
}

const ARC_STAGE_LABELS: Readonly<Record<string, { readonly he: string; readonly en: string }>> = {
  opening: { he: "פתיחה", en: "Opening" },
  kushya: { he: "קושיא", en: "Kushya" },
  mashal: { he: "משל", en: "Mashal" },
  yesod: { he: "יסוד", en: "Yesod" },
  tirutz: { he: "תירוץ", en: "Tirutz" },
  avodah: { he: "עבודה", en: "Avodah" },
};

/** Format an arc signature such as `kushya->yesod->tirutz` into localized labels with directional Unicode arrows. */
export function formatArcSignatureUi(arcSignature: string, lang: UiLang): string {
  const parts = arcSignature
    .split("->")
    .map((s) => s.trim())
    .filter((s) => s !== "");
  if (parts.length === 0) return "";
  const sep = lang === "en" ? " → " : " ← ";
  return parts
    .map((st) => {
      const entry = ARC_STAGE_LABELS[st];
      if (entry !== undefined) {
        return lang === "en" ? entry.en : entry.he;
      }
      return st;
    })
    .join(sep);
}
