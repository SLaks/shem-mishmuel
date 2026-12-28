/**
 * Cross-Year Comparative Parsha Matrix & Chronological River Engine (`crossYearMatrix.ts`).
 *
 * Pure, zero-dependency TypeScript engine powering two synchronized Phase 2 views:
 *   1. **Chronological River (`5670 -> 5686` RTL)**: groups discourses across the
 *      three Sochatchov historical era bands (`pre_wwi_sochatchov`,
 *      `wwi_refugee_lodz`, `post_wwi_poland_otwock`) with solid-gold curves for
 *      explicit `self_refs` and ink/dashed curves for cross-year evolutions &
 *      Parsha <-> Moed calendar bridges (*Vayeshev* <-> *Chanukah* <-> *Miketz*
 *      <-> *Vayigash*).
 *   2. **Comparative Parsha Matrix**: side-by-side chronological columns comparing
 *      Opening Catalyst | Kushya | Core Yesod | Avodah Shift | Shared vs. Unique
 *      Citations across years.
 *
 * Parses `data/indexes/cross_year_matrix.json` when available AND provides a
 * deterministic fallback compiler (`buildCrossYearMatrixFromMaamarim`) from
 * loaded `Maamar` shards so the UI works seamlessly before a full corpus load.
 */

import type { Maamar } from "../types/corpus.ts";
import { formatHebrewYearDisplay, formatNumericHebrewYear, stripNikudStr } from "../utils/format.ts";

/* --------------------------------------------------------------------------
   1. Historical Era Bands & Timeline Constants (5670 -> 5686)
   -------------------------------------------------------------------------- */

export type HistoricalEraId =
  | "pre_wwi_sochatchov"
  | "wwi_refugee_lodz"
  | "post_wwi_poland_otwock";

export interface HistoricalEraBandMeta {
  readonly id: HistoricalEraId;
  readonly order: number;
  readonly yearStart: number;
  readonly yearEnd: number;
  readonly shortLabelHe: string;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly yearsRangeHe: string;
}

export const TIMELINE_MIN_YEAR = 5670;
export const TIMELINE_MAX_YEAR = 5686;

const ERA_PRE_WWI_SOCHATCHOV: HistoricalEraBandMeta = {
  id: "pre_wwi_sochatchov",
  order: 0,
  yearStart: 5670,
  yearEnd: 5674,
  shortLabelHe: "סוכטשוב",
  labelHe: "סוכטשוב (עת״ר–תער״ד)",
  labelEn: "Pre-WWI Sochatchov (עת״ר–תער״ד)",
  yearsRangeHe: "עת״ר–תער״ד",
};

const ERA_WWI_REFUGEE_LODZ: HistoricalEraBandMeta = {
  id: "wwi_refugee_lodz",
  order: 1,
  yearStart: 5675,
  yearEnd: 5678,
  shortLabelHe: "לודז׳ במלחמה",
  labelHe: "לודז׳ במלחמה (תער״ה–תער״ח)",
  labelEn: "Wartime Lodz (תער״ה–תער״ח)",
  yearsRangeHe: "תער״ה–תער״ח",
};

const ERA_POST_WWI_OTWOCK: HistoricalEraBandMeta = {
  id: "post_wwi_poland_otwock",
  order: 2,
  yearStart: 5679,
  yearEnd: 5686,
  shortLabelHe: "אוטבוצק",
  labelHe: "אוטבוצק (עטר״ת–תרפ״ו)",
  labelEn: "Post-WWI Otwock (עטר״ת–תרפ״ו)",
  yearsRangeHe: "עטר״ת–תרפ״ו",
};

export const HISTORICAL_ERA_BANDS: readonly HistoricalEraBandMeta[] = [
  ERA_PRE_WWI_SOCHATCHOV,
  ERA_WWI_REFUGEE_LODZ,
  ERA_POST_WWI_OTWOCK,
];

const ERA_META_BY_ID: Readonly<Record<HistoricalEraId, HistoricalEraBandMeta>> = {
  pre_wwi_sochatchov: ERA_PRE_WWI_SOCHATCHOV,
  wwi_refugee_lodz: ERA_WWI_REFUGEE_LODZ,
  post_wwi_poland_otwock: ERA_POST_WWI_OTWOCK,
};

/** Resolve canonical `HistoricalEraId` from an optional explicit tag or Hebrew year (`5670..5686`). */
export function inferHistoricalEra(
  yearNum: number,
  explicitEra?: string | null,
): HistoricalEraId {
  const norm = (explicitEra ?? "").trim().toLowerCase();
  if (
    norm === "pre_wwi_sochatchov" ||
    norm === "wwi_refugee_lodz" ||
    norm === "post_wwi_poland_otwock"
  ) {
    return norm;
  }
  if (yearNum <= 5674) return "pre_wwi_sochatchov";
  if (yearNum <= 5678) return "wwi_refugee_lodz";
  return "post_wwi_poland_otwock";
}

export function getHistoricalEraMeta(era: HistoricalEraId): HistoricalEraBandMeta {
  return ERA_META_BY_ID[era];
}

/**
 * Compute RTL horizontal percentage (`0` = right edge / `5670`, `100` = left edge / `5686`)
 * for placing a year node along the Chronological River.
 */
export function computeRtlYearPositionPct(
  yearNum: number,
  minYear = TIMELINE_MIN_YEAR,
  maxYear = TIMELINE_MAX_YEAR,
): number {
  const span = Math.max(1, maxYear - minYear);
  const clamped = Math.min(maxYear, Math.max(minYear, yearNum));
  return Number((((clamped - minYear) / span) * 100).toFixed(2));
}

/* --------------------------------------------------------------------------
   2. Calendar Bridge Clusters (Parsha <-> Moed)
   -------------------------------------------------------------------------- */

export interface CalendarBridgeFamily {
  readonly familyId: string;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly sectionIds: readonly string[];
}

const BRIDGE_SECTION_SLUG_ALIASES: Readonly<Record<string, string>> = {
  "ki-tisa": "ki-sisa",
  "acharei-mot": "acharei-mos",
  naso: "nasso",
  shavuos: "shavuot",
  "shabbos-shuvah": "shabbat-shuvah",
  sukkos: "sukkot",
  "shemini-atzeres": "shemini-atzeret",
  "vezot-haberakhah": "vezos-haberachah",
  bereshit: "bereishis",
  vaetchanan: "vaeschanan",
  bechukotai: "bechukosai",
  matot: "matos",
};

function normalizeBridgeSectionSlug(raw: string): string {
  const slug = raw.trim().toLowerCase().replace(/_/g, "-");
  return BRIDGE_SECTION_SLUG_ALIASES[slug] ?? slug;
}

export const CALENDAR_BRIDGE_FAMILIES: readonly CalendarBridgeFamily[] = [
  {
    familyId: "chanukah-joseph-cycle",
    labelHe: "גשר וישב · חנוכה · מקץ · ויגש",
    labelEn: "Bridge: וישב · חנוכה · מקץ · ויגש",
    sectionIds: ["vayeshev", "chanukah", "miketz", "vayigash"],
  },
  {
    familyId: "purim-adar-cycle",
    labelHe: "גשר תצוה · פורים · כי תשא · ויקהל־פקודי",
    labelEn: "Bridge: תצוה · פורים · כי תשא · ויקהל־פקודי",
    sectionIds: ["tetzaveh", "purim", "ki-sisa", "vayakhel", "pekudei"],
  },
  {
    familyId: "pesach-nisan-cycle",
    labelHe: "גשר צו · פסח · שמיני",
    labelEn: "Bridge: צו · פסח · שמיני",
    sectionIds: ["tzav", "pesach", "shemini", "tazria", "metzora"],
  },
  {
    familyId: "shavuot-sivan-cycle",
    labelHe: "גשר בחקותי · במדבר · שבועות · נשא",
    labelEn: "Bridge: בחקותי · במדבר · שבועות · נשא",
    sectionIds: ["bechukosai", "bamidbar", "shavuot", "nasso"],
  },
  {
    familyId: "tishrei-teshuvah-cycle",
    labelHe: "גשר ימי תשובה · ראש השנה · סוכות · שמיני עצרת",
    labelEn: "Bridge: ימי תשובה · ראש השנה · סוכות · שמיני עצרת",
    sectionIds: [
      "nitzavim",
      "vayeilech",
      "erev-rosh-hashanah",
      "rosh-hashanah",
      "shabbat-shuvah",
      "yom-kippur",
      "haazinu",
      "sukkot",
      "shabbat-chol-hamoed-sukkot",
      "hoshana-rabbah",
      "shemini-atzeret",
      "vezos-haberachah",
      "bereishis",
    ],
  },
  {
    familyId: "three-weeks-nachamu-cycle",
    labelHe: "גשר בין המצרים · תשעה באב · נחמו",
    labelEn: "Bridge: בין המצרים · תשעה באב · נחמו",
    sectionIds: ["pinchas", "matos", "masei", "devarim", "vaeschanan", "eikev"],
  },
  {
    familyId: "arba-parshiyos-cycle",
    labelHe: "גשר ארבע פרשיות · פורים · פסח",
    labelEn: "Bridge: ארבע פרשיות · פורים · פסח",
    sectionIds: ["shekalim", "zachor", "parah", "hachodesh", "purim", "pesach"],
  },
  {
    familyId: "sefirat-haomer-cycle",
    labelHe: "גשר ימי ספירת העומר · פסח · שבועות",
    labelEn: "Bridge: ימי ספירת העומר · פסח · שבועות",
    sectionIds: ["pesach", "acharei-mos", "kedoshim", "emor", "behar", "bechukosai", "shavuot"],
  },
];

/** Movable same-year liturgical neighbors supplementing CALENDAR_BRIDGE_FAMILIES (smlib.catalog.MOVABLE_SAME_YEAR_NEIGHBORS). */
const MOVABLE_NEIGHBOR_BRIDGES: readonly {
  readonly a: string;
  readonly b: string;
  readonly familyId: string;
  readonly labelHe: string;
  readonly labelEn: string;
}[] = [
  {
    a: "purim",
    b: "vayikra",
    familyId: "purim-adar-cycle",
    labelHe: "גשר פורים · ויקרא",
    labelEn: "Bridge: פורים · ויקרא",
  },
];

const SECTION_TO_BRIDGE_FAMILIES: ReadonlyMap<string, readonly CalendarBridgeFamily[]> = (() => {
  const m = new Map<string, CalendarBridgeFamily[]>();
  for (const fam of CALENDAR_BRIDGE_FAMILIES) {
    for (const sec of fam.sectionIds) {
      const norm = normalizeBridgeSectionSlug(sec);
      let arr = m.get(norm);
      if (arr === undefined) {
        arr = [];
        m.set(norm, arr);
      }
      arr.push(fam);
    }
  }
  return m;
})();

export interface CalendarBridgeMatch {
  readonly isBridge: boolean;
  readonly familyId?: string;
  readonly labelHe?: string;
  readonly labelEn?: string;
}

/** Check whether two distinct `section_id`s belong to a Parsha <-> Moed calendar bridge. */
export function detectCalendarBridgePair(
  sectionA: string,
  sectionB: string,
): CalendarBridgeMatch {
  const a = normalizeBridgeSectionSlug(sectionA);
  const b = normalizeBridgeSectionSlug(sectionB);
  if (a === "" || b === "" || a === b) {
    return { isBridge: false };
  }
  const famsA = SECTION_TO_BRIDGE_FAMILIES.get(a);
  if (famsA !== undefined) {
    for (const fam of famsA) {
      if (fam.sectionIds.includes(b)) {
        return {
          isBridge: true,
          familyId: fam.familyId,
          labelHe: fam.labelHe,
          labelEn: fam.labelEn,
        };
      }
    }
  }
  for (const extra of MOVABLE_NEIGHBOR_BRIDGES) {
    if ((a === extra.a && b === extra.b) || (a === extra.b && b === extra.a)) {
      return {
        isBridge: true,
        familyId: extra.familyId,
        labelHe: extra.labelHe,
        labelEn: extra.labelEn,
      };
    }
  }
  return { isBridge: false };
}

function detectGroupCalendarBridge(sectionIds: readonly string[]): CalendarBridgeMatch {
  const uniq = [...new Set(sectionIds.map((s) => s.trim().toLowerCase()).filter(Boolean))];
  if (uniq.length < 2) return { isBridge: false };
  for (let i = 0; i < uniq.length; i++) {
    for (let j = i + 1; j < uniq.length; j++) {
      const a = uniq[i];
      const b = uniq[j];
      if (a === undefined || b === undefined) continue;
      const hit = detectCalendarBridgePair(a, b);
      if (hit.isBridge) return hit;
    }
  }
  return { isBridge: false };
}

/* --------------------------------------------------------------------------
   3. Evolution Kinds & Data Contracts
   -------------------------------------------------------------------------- */

export type CrossYearEvolutionKind =
  | "explicit_self_ref"
  | "deepens_mechanism"
  | "shifts_wartime_emphasis"
  | "contrasts_earlier_year"
  | "same_yesod"
  | "calendar_bridge"
  | "shared_anchor_revisit";

export type RiverEdgeStrokeStyle = "solid_gold" | "solid_ink" | "dashed_ink";

export interface EvolutionKindMeta {
  readonly kind: CrossYearEvolutionKind;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly defaultStrokeStyle: RiverEdgeStrokeStyle;
}

export const CROSS_YEAR_EVOLUTION_META: Readonly<
  Record<CrossYearEvolutionKind, EvolutionKindMeta>
> = {
  explicit_self_ref: {
    kind: "explicit_self_ref",
    labelHe: "הפניה עצמית מפורשת",
    labelEn: "Explicit Author Self-Ref",
    defaultStrokeStyle: "solid_gold",
  },
  deepens_mechanism: {
    kind: "deepens_mechanism",
    labelHe: "העמקת היסוד",
    labelEn: "Deepens Mechanism",
    defaultStrokeStyle: "solid_ink",
  },
  shifts_wartime_emphasis: {
    kind: "shifts_wartime_emphasis",
    labelHe: "שינוי הדגש בימי המלחמה",
    labelEn: "Shifts Wartime Emphasis",
    defaultStrokeStyle: "solid_ink",
  },
  contrasts_earlier_year: {
    kind: "contrasts_earlier_year",
    labelHe: "מהלך חדש לעומת שנה קודמת",
    labelEn: "Contrasts Earlier Year",
    defaultStrokeStyle: "solid_ink",
  },
  same_yesod: {
    kind: "same_yesod",
    labelHe: "חזרה על אותו יסוד",
    labelEn: "Revisits Same Yesod",
    defaultStrokeStyle: "dashed_ink",
  },
  calendar_bridge: {
    kind: "calendar_bridge",
    labelHe: "גשר פרשה–מועד",
    labelEn: "Parsha–Moed Bridge",
    defaultStrokeStyle: "dashed_ink",
  },
  shared_anchor_revisit: {
    kind: "shared_anchor_revisit",
    labelHe: "עיון חוזר במקור משותף",
    labelEn: "Shared Anchor Revisit",
    defaultStrokeStyle: "dashed_ink",
  },
};

export interface CrossYearAnchorRef {
  readonly sefariaRef: string;
  readonly displayHe: string;
}

export interface CrossYearEvolutionEdge {
  readonly fromMaamarId: string;
  readonly toMaamarId: string;
  readonly kind: CrossYearEvolutionKind;
  readonly strokeStyle: RiverEdgeStrokeStyle;
  readonly verified: boolean;
  readonly noteHe?: string;
  readonly sharedAnchors: readonly string[];
}

export interface CrossYearRow {
  readonly maamarId: string;
  readonly titleHe: string;
  readonly sectionId: string;
  readonly sectionTitleHe: string;
  readonly yearNum: number;
  readonly yearHe: string;
  readonly historicalEra: HistoricalEraId;
  readonly eraLabelHe: string;
  readonly sequenceInYear: number;
  readonly openingCatalystHe: string;
  readonly openingAnchorRef?: string;
  readonly kushyaHe: string;
  readonly coreYesodHe: string;
  readonly avodahHe: string;
  readonly anchors: readonly CrossYearAnchorRef[];
  readonly sharedAnchorRefs: readonly string[];
  readonly uniqueAnchorRefs: readonly string[];
}

export interface CrossYearGroup {
  readonly groupId: string;
  readonly titleHe: string;
  readonly basis?: string;
  readonly anchorRef?: string;
  readonly anchorDisplayHe?: string;
  readonly sectionIds: readonly string[];
  readonly isCalendarBridge: boolean;
  readonly calendarBridgeFamilyId?: string;
  readonly calendarBridgeLabelHe?: string;
  readonly yearMin: number;
  readonly yearMax: number;
  readonly yearSpan: number;
  readonly distinctYearCount: number;
  readonly erasSpanned: readonly HistoricalEraId[];
  readonly rows: readonly CrossYearRow[];
  readonly sharedAnchors: readonly CrossYearAnchorRef[];
  readonly universalAnchorRefs: readonly string[];
  readonly uniqueAnchorsByMaamar: Readonly<Record<string, readonly CrossYearAnchorRef[]>>;
  readonly evolutionEdges: readonly CrossYearEvolutionEdge[];
}

export interface CrossYearEraStat {
  readonly era: HistoricalEraId;
  readonly shortLabelHe: string;
  readonly labelHe: string;
  readonly labelEn: string;
  readonly yearStart: number;
  readonly yearEnd: number;
  readonly rowCount: number;
}

export interface CompiledCrossYearMatrix {
  readonly schemaVersion: string;
  readonly generatedAt?: string;
  readonly groups: readonly CrossYearGroup[];
  readonly groupById: ReadonlyMap<string, CrossYearGroup>;
  readonly groupIdsByMaamar: ReadonlyMap<string, readonly string[]>;
  readonly eraStats: readonly CrossYearEraStat[];
}

/* --------------------------------------------------------------------------
   4. Shared vs. Unique Citation Anchor Diffing
   -------------------------------------------------------------------------- */

export interface SharedAnchorSummary {
  readonly sefariaRef: string;
  readonly displayHe: string;
  readonly occurrenceCount: number;
  readonly maamarIds: readonly string[];
  readonly isUniversal: boolean;
}

export interface GroupAnchorDiff {
  readonly sharedAnchors: readonly SharedAnchorSummary[];
  readonly universalAnchorRefs: readonly string[];
  readonly uniqueByMaamar: Readonly<Record<string, readonly CrossYearAnchorRef[]>>;
  readonly sharedRefsByMaamar: Readonly<Record<string, readonly string[]>>;
}

/**
 * Diff citation anchors across the chronological rows of a cross-year group,
 * separating anchors shared by `>= 2` years from anchors unique to a single year.
 */
export function diffGroupCitationAnchors(
  rows: readonly Pick<CrossYearRow, "maamarId" | "anchors">[],
): GroupAnchorDiff {
  const refOwners = new Map<string, { displayHe: string; maamarIds: Set<string> }>();

  for (const row of rows) {
    for (const anc of row.anchors) {
      const key = anc.sefariaRef.trim();
      if (key === "") continue;
      let entry = refOwners.get(key);
      if (entry === undefined) {
        entry = { displayHe: anc.displayHe || key, maamarIds: new Set() };
        refOwners.set(key, entry);
      } else if (entry.displayHe === key && anc.displayHe !== "" && anc.displayHe !== key) {
        entry.displayHe = anc.displayHe;
      }
      entry.maamarIds.add(row.maamarId);
    }
  }

  const sharedAnchors: SharedAnchorSummary[] = [];
  const universalAnchorRefs: string[] = [];
  const sharedSet = new Set<string>();
  const rowCount = rows.length;

  for (const [sefariaRef, info] of refOwners.entries()) {
    const owners = [...info.maamarIds];
    if (owners.length >= 2) {
      sharedSet.add(sefariaRef);
      const isUniversal = rowCount >= 2 && owners.length === rowCount;
      if (isUniversal) universalAnchorRefs.push(sefariaRef);
      sharedAnchors.push({
        sefariaRef,
        displayHe: info.displayHe,
        occurrenceCount: owners.length,
        maamarIds: owners,
        isUniversal,
      });
    }
  }

  sharedAnchors.sort((a, b) => {
    const cd = b.occurrenceCount - a.occurrenceCount;
    return cd !== 0 ? cd : a.displayHe.localeCompare(b.displayHe, "he");
  });

  const uniqueByMaamar: Record<string, readonly CrossYearAnchorRef[]> = {};
  const sharedRefsByMaamar: Record<string, readonly string[]> = {};

  for (const row of rows) {
    const seen = new Set<string>();
    const uniq: CrossYearAnchorRef[] = [];
    const sharedForRow: string[] = [];
    for (const anc of row.anchors) {
      const key = anc.sefariaRef.trim();
      if (key === "" || seen.has(key)) continue;
      seen.add(key);
      if (sharedSet.has(key)) {
        sharedForRow.push(key);
      } else {
        uniq.push({ sefariaRef: key, displayHe: anc.displayHe || key });
      }
    }
    uniqueByMaamar[row.maamarId] = uniq;
    sharedRefsByMaamar[row.maamarId] = sharedForRow;
  }

  return {
    sharedAnchors,
    universalAnchorRefs,
    uniqueByMaamar,
    sharedRefsByMaamar,
  };
}

/* --------------------------------------------------------------------------
   5. Parser & Compiler for `data/indexes/cross_year_matrix.json`
   -------------------------------------------------------------------------- */

function isPlainObj(v: unknown): v is Readonly<Record<string, unknown>> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function readStr(obj: Readonly<Record<string, unknown>>, keys: readonly string[]): string {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim() !== "") return v.trim();
  }
  return "";
}

function readNum(obj: Readonly<Record<string, unknown>>, keys: readonly string[]): number | undefined {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "number" && Number.isFinite(v)) return Math.trunc(v);
  }
  return undefined;
}

function coerceEvolutionKind(raw: unknown): CrossYearEvolutionKind {
  if (typeof raw === "string") {
    const k = raw.trim().toLowerCase();
    if (k === "explicit_self_ref" || k === "self_ref") return "explicit_self_ref";
    if (k === "deepens_mechanism") return "deepens_mechanism";
    if (k === "shifts_wartime_emphasis") return "shifts_wartime_emphasis";
    if (k === "contrasts_earlier_year") return "contrasts_earlier_year";
    if (k === "same_yesod") return "same_yesod";
    if (k === "calendar_bridge") return "calendar_bridge";
    if (k === "shared_anchor_revisit" || k === "cross_year_evolution") {
      return "shared_anchor_revisit";
    }
  }
  return "shared_anchor_revisit";
}

function resolveStrokeStyle(
  kind: CrossYearEvolutionKind,
  verified: boolean,
): RiverEdgeStrokeStyle {
  if (kind === "explicit_self_ref") return "solid_gold";
  if (verified) return "solid_ink";
  return "dashed_ink";
}

function parseAnchorList(raw: unknown): readonly CrossYearAnchorRef[] {
  if (!Array.isArray(raw)) return [];
  const out: CrossYearAnchorRef[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    let ref = "";
    let display = "";
    if (typeof item === "string") {
      ref = item.trim();
      display = ref;
    } else if (isPlainObj(item)) {
      ref = readStr(item, ["sefaria_ref", "sefariaRef", "ref", "anchor_ref"]);
      display = readStr(item, ["display_he", "display_ref_he", "displayHe", "label_he"]) || ref;
    }
    if (ref !== "" && !seen.has(ref)) {
      seen.add(ref);
      out.push({ sefariaRef: ref, displayHe: display });
    }
  }
  return out;
}

function parseRawRow(raw: unknown): Omit<CrossYearRow, "sharedAnchorRefs" | "uniqueAnchorRefs"> | null {
  if (!isPlainObj(raw)) return null;
  const maamarId = readStr(raw, ["maamar_id", "maamarId", "id"]);
  if (maamarId === "") return null;

  const yearNum = readNum(raw, ["year_num", "year_numeric", "yearNum", "year"]) ?? TIMELINE_MIN_YEAR;
  const yearHe = formatHebrewYearDisplay(readStr(raw, ["year_he", "yearHe"])) || formatNumericHebrewYear(yearNum);
  const historicalEra = inferHistoricalEra(
    yearNum,
    readStr(raw, ["historical_era", "historicalEra", "era"]),
  );
  const eraMeta = getHistoricalEraMeta(historicalEra);
  const sectionId =
    readStr(raw, ["section_id", "parsha_id", "sectionId"]) ||
    (maamarId.split("-")[0] ?? "");
  const sectionTitleHe = readStr(raw, ["section_title_he", "sectionTitleHe"]) || sectionId;
  const sequenceInYear = readNum(raw, ["sequence_in_year", "sequenceInYear", "seq"]) ?? 1;
  const titleHe = readStr(raw, ["title_he", "header_he", "titleHe"]) || maamarId;

  const openingAnchorRef = readStr(raw, [
    "opening_anchor_ref",
    "openingAnchorRef",
    "opening_catalyst_ref",
  ]);
  const openingCatalystHe = readStr(raw, [
    "opening_catalyst_he",
    "openingCatalystHe",
    "opening_anchor_he",
    "dibur_hamatchil_he",
  ]);
  const kushyaHe = readStr(raw, ["kushya_he", "kushyaHe", "question_he"]);
  const coreYesodHe = readStr(raw, ["core_yesod_he", "coreYesodHe", "yesod_he"]);
  const avodahHe = readStr(raw, ["avodah_he", "avodahHe", "avodah_takeaway_he"]);

  const anchors: CrossYearAnchorRef[] = [];
  const seenAnchors = new Set<string>();
  for (const anc of [
    ...parseAnchorList(raw["anchors"]),
    ...parseAnchorList(raw["shared_anchors"]),
    ...parseAnchorList(raw["unique_anchors"]),
    ...parseAnchorList(raw["citation_anchors"]),
  ]) {
    if (!seenAnchors.has(anc.sefariaRef)) {
      seenAnchors.add(anc.sefariaRef);
      anchors.push(anc);
    }
  }
  if (openingAnchorRef !== "" && !seenAnchors.has(openingAnchorRef)) {
    anchors.unshift({
      sefariaRef: openingAnchorRef,
      displayHe: openingCatalystHe || openingAnchorRef,
    });
  }

  return {
    maamarId,
    titleHe,
    sectionId,
    sectionTitleHe,
    yearNum,
    yearHe,
    historicalEra,
    eraLabelHe: readStr(raw, ["era_label_he", "eraLabelHe"]) || eraMeta.labelHe,
    sequenceInYear,
    openingCatalystHe,
    ...(openingAnchorRef !== "" ? { openingAnchorRef } : {}),
    kushyaHe,
    coreYesodHe,
    avodahHe,
    anchors,
  };
}

function parseRawEdges(raw: unknown): readonly CrossYearEvolutionEdge[] {
  if (!Array.isArray(raw)) return [];
  const out: CrossYearEvolutionEdge[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    if (!isPlainObj(item)) continue;
    const fromMaamarId = readStr(item, [
      "from_maamar_id",
      "source_maamar_id",
      "fromMaamarId",
      "src",
      "from",
    ]);
    const toMaamarId = readStr(item, [
      "to_maamar_id",
      "target_maamar_id",
      "toMaamarId",
      "dst",
      "to",
    ]);
    if (fromMaamarId === "" || toMaamarId === "" || fromMaamarId === toMaamarId) continue;

    const rawProvenance =
      typeof item["provenance"] === "string"
        ? item["provenance"].trim().toLowerCase()
        : "";
    const kind = coerceEvolutionKind(
      item["relation"] ??
        item["kind"] ??
        item["evolution_kind"] ??
        item["relation_kind"] ??
        item["edge_kind"] ??
        (rawProvenance === "explicit_self_ref" ? "explicit_self_ref" : undefined),
    );
    const explicitVerified =
      typeof item["verified"] === "boolean"
        ? item["verified"]
        : typeof item["blind_verified"] === "boolean"
          ? item["blind_verified"]
          : rawProvenance === "explicit_self_ref" ||
              rawProvenance === "blind_verified" ||
              kind === "explicit_self_ref";
    const strokeStyle = resolveStrokeStyle(kind, explicitVerified);
    const noteHe = readStr(item, ["note_he", "evolution_note_he", "noteHe", "summary_he"]);
    const sharedAnchors = [
      ...new Set([
        ...parseAnchorList(item["shared_refs"]).map((a) => a.sefariaRef),
        ...parseAnchorList(item["shared_anchors"]).map((a) => a.sefariaRef),
      ]),
    ];

    const dedupKey = `${fromMaamarId}=>${toMaamarId}:${kind}`;
    if (seen.has(dedupKey)) continue;
    seen.add(dedupKey);

    out.push({
      fromMaamarId,
      toMaamarId,
      kind,
      strokeStyle,
      verified: explicitVerified,
      ...(noteHe !== "" ? { noteHe } : {}),
      sharedAnchors,
    });
  }
  return out;
}

function finalizeCompiledMatrix(
  schemaVersion: string,
  generatedAt: string | undefined,
  groups: readonly CrossYearGroup[],
): CompiledCrossYearMatrix {
  const sortedGroups = [...groups].sort((a, b) => {
    const yd = b.distinctYearCount - a.distinctYearCount;
    if (yd !== 0) return yd;
    const rd = b.rows.length - a.rows.length;
    if (rd !== 0) return rd;
    const sd = b.yearSpan - a.yearSpan;
    if (sd !== 0) return sd;
    return a.titleHe.localeCompare(b.titleHe, "he");
  });

  const groupById = new Map<string, CrossYearGroup>();
  const groupIdsByMaamarMut = new Map<string, string[]>();
  const eraRowCounts: Record<HistoricalEraId, number> = {
    pre_wwi_sochatchov: 0,
    wwi_refugee_lodz: 0,
    post_wwi_poland_otwock: 0,
  };
  const countedEraMaamarim = new Set<string>();

  for (const g of sortedGroups) {
    groupById.set(g.groupId, g);
    for (const row of g.rows) {
      let ids = groupIdsByMaamarMut.get(row.maamarId);
      if (ids === undefined) {
        ids = [];
        groupIdsByMaamarMut.set(row.maamarId, ids);
      }
      if (!ids.includes(g.groupId)) ids.push(g.groupId);

      if (!countedEraMaamarim.has(row.maamarId)) {
        countedEraMaamarim.add(row.maamarId);
        eraRowCounts[row.historicalEra] += 1;
      }
    }
  }

  const eraStats: CrossYearEraStat[] = HISTORICAL_ERA_BANDS.map((band) => ({
    era: band.id,
    shortLabelHe: band.shortLabelHe,
    labelHe: band.labelHe,
    labelEn: band.labelEn,
    yearStart: band.yearStart,
    yearEnd: band.yearEnd,
    rowCount: eraRowCounts[band.id],
  }));

  return {
    schemaVersion,
    ...(generatedAt !== undefined && generatedAt !== "" ? { generatedAt } : {}),
    groups: sortedGroups,
    groupById,
    groupIdsByMaamar: groupIdsByMaamarMut,
    eraStats,
  };
}

function buildFinalizedGroup(params: {
  readonly groupId: string;
  readonly titleHe: string;
  readonly basis?: string;
  readonly anchorRef?: string;
  readonly anchorDisplayHe?: string;
  readonly explicitCalendarBridge?: boolean;
  readonly explicitDistinctYearCount?: number;
  readonly rawRows: readonly Omit<CrossYearRow, "sharedAnchorRefs" | "uniqueAnchorRefs">[];
  readonly rawEdges: readonly CrossYearEvolutionEdge[];
  readonly groupSharedAnchors?: readonly CrossYearAnchorRef[];
}): CrossYearGroup | null {
  if (params.rawRows.length === 0) return null;

  // Deduplicate rows by maamarId and sort strictly chronologically (5670 -> 5686)
  const rowMap = new Map<string, Omit<CrossYearRow, "sharedAnchorRefs" | "uniqueAnchorRefs">>();
  for (const r of params.rawRows) {
    if (!rowMap.has(r.maamarId)) rowMap.set(r.maamarId, r);
  }
  const sortedRaw = [...rowMap.values()].sort((a, b) => {
    const yd = a.yearNum - b.yearNum;
    if (yd !== 0) return yd;
    const sd = a.sequenceInYear - b.sequenceInYear;
    return sd !== 0 ? sd : a.maamarId.localeCompare(b.maamarId);
  });

  const anchorDiff = diffGroupCitationAnchors(sortedRaw);
  const rows: CrossYearRow[] = sortedRaw.map((r) => ({
    ...r,
    sharedAnchorRefs: anchorDiff.sharedRefsByMaamar[r.maamarId] ?? [],
    uniqueAnchorRefs: (anchorDiff.uniqueByMaamar[r.maamarId] ?? []).map((a) => a.sefariaRef),
  }));

  const sectionIds = [...new Set(rows.map((r) => r.sectionId).filter(Boolean))];
  const bridgeHit = detectGroupCalendarBridge(sectionIds);
  const isCalendarBridge = params.explicitCalendarBridge === true || bridgeHit.isBridge;

  const yearMin = rows[0]?.yearNum ?? TIMELINE_MIN_YEAR;
  const yearMax = rows[rows.length - 1]?.yearNum ?? yearMin;
  const computedDistinctYears = new Set(rows.map((r) => r.yearNum)).size;
  const distinctYearCount =
    params.explicitDistinctYearCount !== undefined && params.explicitDistinctYearCount >= 1
      ? params.explicitDistinctYearCount
      : Math.max(1, computedDistinctYears);
  const erasSpanned: HistoricalEraId[] = [];
  for (const band of HISTORICAL_ERA_BANDS) {
    if (rows.some((r) => r.historicalEra === band.id)) {
      erasSpanned.push(band.id);
    }
  }

  // Merge group-level shared anchors if the payload provided them without duplicating row anchors
  const sharedAnchors: CrossYearAnchorRef[] = anchorDiff.sharedAnchors.map((sa) => ({
    sefariaRef: sa.sefariaRef,
    displayHe: sa.displayHe,
  }));
  for (const extra of params.groupSharedAnchors ?? []) {
    if (!sharedAnchors.some((a) => a.sefariaRef === extra.sefariaRef)) {
      sharedAnchors.push(extra);
    }
  }

  // Synthesize chronological evolution edges if none were explicitly supplied
  const evolutionEdges: CrossYearEvolutionEdge[] = [...params.rawEdges];
  if (evolutionEdges.length === 0 && rows.length >= 2) {
    const sharedRefList = sharedAnchors.map((a) => a.sefariaRef);
    for (let i = 0; i + 1 < rows.length; i++) {
      const prev = rows[i];
      const next = rows[i + 1];
      if (prev === undefined || next === undefined) continue;
      const pairBridge = detectCalendarBridgePair(prev.sectionId, next.sectionId);
      const kind: CrossYearEvolutionKind = pairBridge.isBridge
        ? "calendar_bridge"
        : "shared_anchor_revisit";
      evolutionEdges.push({
        fromMaamarId: prev.maamarId,
        toMaamarId: next.maamarId,
        kind,
        strokeStyle: resolveStrokeStyle(kind, false),
        verified: false,
        sharedAnchors: sharedRefList,
      });
    }
  }

  return {
    groupId: params.groupId,
    titleHe: params.titleHe,
    ...(params.basis !== undefined && params.basis !== "" ? { basis: params.basis } : {}),
    ...(params.anchorRef !== undefined && params.anchorRef !== ""
      ? { anchorRef: params.anchorRef }
      : {}),
    ...(params.anchorDisplayHe !== undefined && params.anchorDisplayHe !== ""
      ? { anchorDisplayHe: params.anchorDisplayHe }
      : {}),
    sectionIds,
    isCalendarBridge,
    ...(bridgeHit.familyId !== undefined ? { calendarBridgeFamilyId: bridgeHit.familyId } : {}),
    ...(bridgeHit.labelHe !== undefined ? { calendarBridgeLabelHe: bridgeHit.labelHe } : {}),
    yearMin,
    yearMax,
    yearSpan: Math.max(0, yearMax - yearMin),
    distinctYearCount,
    erasSpanned,
    rows,
    sharedAnchors,
    universalAnchorRefs: anchorDiff.universalAnchorRefs,
    uniqueAnchorsByMaamar: anchorDiff.uniqueByMaamar,
    evolutionEdges,
  };
}

/**
 * Parse and compile `data/indexes/cross_year_matrix.json` into a strictly typed,
 * indexed `CompiledCrossYearMatrix` with era stats and anchor diffs.
 */
export function compileCrossYearMatrix(rawDoc: unknown): CompiledCrossYearMatrix {
  if (!isPlainObj(rawDoc)) {
    return finalizeCompiledMatrix("2.0.0", undefined, []);
  }
  const schemaVersion = readStr(rawDoc, ["schema_version", "schemaVersion"]) || "2.0.0";
  const generatedAt = readStr(rawDoc, ["generated_at", "generatedAt"]) || undefined;
  const rawGroupsField = rawDoc["groups"] ?? rawDoc["matrix_groups"] ?? rawDoc["clusters"];
  const rawGroups: readonly unknown[] = Array.isArray(rawGroupsField) ? rawGroupsField : [];

  const groups: CrossYearGroup[] = [];
  for (let idx = 0; idx < rawGroups.length; idx++) {
    const rg: unknown = rawGroups[idx];
    if (!isPlainObj(rg)) continue;

    const groupId =
      readStr(rg, ["group_id", "groupId", "id", "cluster_id"]) || `cy-group-${String(idx + 1)}`;
    const anchorRef = readStr(rg, [
      "anchor_ref",
      "opening_anchor_ref",
      "base_ref",
      "sefaria_ref",
    ]);
    const anchorDisplayHe = readStr(rg, [
      "anchor_display_he",
      "display_ref_he",
      "display_he",
    ]);
    const titleHe =
      readStr(rg, ["title_he", "label_he", "titleHe"]) ||
      anchorDisplayHe ||
      anchorRef ||
      groupId;

    const rawRowsField = rg["rows"] ?? rg["years"] ?? rg["entries"] ?? rg["maamarim"];
    const rawRowsArr: readonly unknown[] = Array.isArray(rawRowsField) ? rawRowsField : [];
    const parsedRows: Omit<CrossYearRow, "sharedAnchorRefs" | "uniqueAnchorRefs">[] = [];
    const rowNestedEdges: CrossYearEvolutionEdge[] = [];

    for (const rr of rawRowsArr) {
      const pr = parseRawRow(rr);
      if (pr !== null) parsedRows.push(pr);
      if (isPlainObj(rr) && Array.isArray(rr["evolution_edges"])) {
        rowNestedEdges.push(...parseRawEdges(rr["evolution_edges"]));
      }
    }

    const edgeDedup = new Map<string, CrossYearEvolutionEdge>();
    for (const edge of [
      ...parseRawEdges(rg["evolution_edges"] ?? rg["edges"]),
      ...rowNestedEdges,
    ]) {
      const ek = `${edge.fromMaamarId}=>${edge.toMaamarId}:${edge.kind}`;
      const prev = edgeDedup.get(ek);
      if (prev === undefined || (!prev.verified && edge.verified)) {
        edgeDedup.set(ek, edge);
      }
    }
    const groupEdges = [...edgeDedup.values()];
    const groupShared = parseAnchorList(rg["shared_anchors"]);
    const explicitBridge =
      typeof rg["is_calendar_bridge"] === "boolean"
        ? rg["is_calendar_bridge"]
        : typeof rg["calendar_bridge"] === "boolean"
          ? rg["calendar_bridge"]
          : undefined;

    const basis = typeof rg["basis"] === "string" ? rg["basis"].trim() : "";
    const explicitDistinctYearCount = readNum(rg, ["distinct_year_count", "distinctYearCount"]);
    const finalized = buildFinalizedGroup({
      groupId,
      titleHe,
      ...(basis !== "" ? { basis } : {}),
      ...(anchorRef !== "" ? { anchorRef } : {}),
      ...(anchorDisplayHe !== "" ? { anchorDisplayHe } : {}),
      ...(explicitBridge !== undefined ? { explicitCalendarBridge: explicitBridge } : {}),
      ...(explicitDistinctYearCount !== undefined ? { explicitDistinctYearCount } : {}),
      rawRows: parsedRows,
      rawEdges: groupEdges,
      groupSharedAnchors: groupShared,
    });
    if (finalized !== null) {
      groups.push(finalized);
    }
  }

  return finalizeCompiledMatrix(schemaVersion, generatedAt, groups);
}

/* --------------------------------------------------------------------------
   6. Deterministic Fallback Builder from Loaded `Maamar` Shards
   -------------------------------------------------------------------------- */

function collectMaamarAnchors(maamar: Maamar): readonly CrossYearAnchorRef[] {
  const out: CrossYearAnchorRef[] = [];
  const seen = new Set<string>();
  const push = (ref: string | undefined, displayHe: string | undefined): void => {
    const cleanRef = (ref ?? "").trim();
    if (cleanRef === "" || seen.has(cleanRef)) return;
    seen.add(cleanRef);
    out.push({ sefariaRef: cleanRef, displayHe: (displayHe ?? "").trim() || cleanRef });
  };

  push(maamar.mavo?.opening_anchor?.sefaria_ref, maamar.mavo?.opening_anchor?.display_ref_he);
  for (const cit of maamar.citations ?? []) {
    push(cit.sefaria_ref, cit.display_ref_he);
  }
  return out;
}

function maamarToRawRow(
  maamar: Maamar,
): Omit<CrossYearRow, "sharedAnchorRefs" | "uniqueAnchorRefs"> {
  const era = inferHistoricalEra(maamar.year.numeric, maamar.year.historical_era);
  const eraMeta = getHistoricalEraMeta(era);
  const openingRef = maamar.mavo?.opening_anchor?.sefaria_ref?.trim() ?? "";
  const openingCatalystHe =
    maamar.mavo?.opening_anchor?.display_ref_he?.trim() ||
    maamar.mavo?.opening_anchor?.focus_quote_he?.trim() ||
    maamar.title.dibur_hamatchil_he;
  const firstKushya = maamar.mavo?.kushyos?.[0];
  const kushyaHe = firstKushya
    ? firstKushya.question_he || firstKushya.label_he
    : "";
  const coreYesodHe =
    maamar.mavo?.core_yesod?.statement_he.trim() ||
    maamar.mavo?.summary_he.trim() ||
    "";
  const avodahHe = maamar.mavo?.avodah_takeaway_he?.trim() ?? "";

  return {
    maamarId: maamar.maamar_id,
    titleHe: maamar.title.header_he,
    sectionId: maamar.section_id,
    sectionTitleHe: maamar.section_id,
    yearNum: maamar.year.numeric,
    yearHe: formatHebrewYearDisplay(maamar.year.hebrew) || formatNumericHebrewYear(maamar.year.numeric),
    historicalEra: era,
    eraLabelHe: maamar.year.era_label_he ?? eraMeta.labelHe,
    sequenceInYear: maamar.sequence_in_year,
    openingCatalystHe,
    ...(openingRef !== "" ? { openingAnchorRef: openingRef } : {}),
    kushyaHe,
    coreYesodHe,
    avodahHe,
    anchors: collectMaamarAnchors(maamar),
  };
}

/**
 * Deterministic fallback builder creating a `CompiledCrossYearMatrix` directly
 * from loaded `Maamar` shards by grouping discourses that share an opening anchor,
 * `kushya_target` citation, explicit `self_ref`, or high-IDF citation anchor
 * across distinct years or Parsha <-> Moed calendar bridges.
 */
export function buildCrossYearMatrixFromMaamarim(
  maamarim: readonly Maamar[],
): CompiledCrossYearMatrix {
  if (maamarim.length < 2) {
    return finalizeCompiledMatrix("2.0.0-fallback", undefined, []);
  }

  const byId = new Map<string, Maamar>();
  const rowById = new Map<string, Omit<CrossYearRow, "sharedAnchorRefs" | "uniqueAnchorRefs">>();
  const anchorDf = new Map<string, Set<string>>();
  const anchorDisplay = new Map<string, string>();

  for (const m of maamarim) {
    byId.set(m.maamar_id, m);
    const row = maamarToRawRow(m);
    rowById.set(m.maamar_id, row);
    for (const anc of row.anchors) {
      let set = anchorDf.get(anc.sefariaRef);
      if (set === undefined) {
        set = new Set();
        anchorDf.set(anc.sefariaRef, set);
      }
      set.add(m.maamar_id);
      if (!anchorDisplay.has(anc.sefariaRef) || anchorDisplay.get(anc.sefariaRef) === anc.sefariaRef) {
        anchorDisplay.set(anc.sefariaRef, anc.displayHe);
      }
    }
  }

  const highIdfCap = Math.max(4, Math.ceil(maamarim.length * 0.35));
  const candidateBuckets = new Map<
    string,
    {
      readonly titleHe: string;
      readonly anchorRef?: string;
      readonly anchorDisplayHe?: string;
      readonly memberIds: Set<string>;
      readonly explicitSelfRefPairs: Set<string>;
    }
  >();

  const ensureBucket = (
    key: string,
    titleHe: string,
    anchorRef?: string,
    anchorDisplayHe?: string,
  ) => {
    let b = candidateBuckets.get(key);
    if (b === undefined) {
      b = {
        titleHe,
        ...(anchorRef !== undefined ? { anchorRef } : {}),
        ...(anchorDisplayHe !== undefined ? { anchorDisplayHe } : {}),
        memberIds: new Set(),
        explicitSelfRefPairs: new Set(),
      };
      candidateBuckets.set(key, b);
    }
    return b;
  };

  // 1. Group by opening anchor or kushya_target / high-IDF shared anchor
  for (const m of maamarim) {
    const openRef = m.mavo?.opening_anchor?.sefaria_ref?.trim() ?? "";
    if (openRef !== "") {
      const disp = m.mavo?.opening_anchor?.display_ref_he?.trim() || anchorDisplay.get(openRef) || openRef;
      ensureBucket(`open:${openRef}`, disp, openRef, disp).memberIds.add(m.maamar_id);
    }

    for (const cit of m.citations ?? []) {
      const ref = (cit.sefaria_ref ?? "").trim();
      if (ref === "" || ref === openRef) continue;
      const df = anchorDf.get(ref)?.size ?? 0;
      const isKushyaTarget = cit.usage_role === "kushya_target";
      if (df >= 2 && (isKushyaTarget || df <= highIdfCap)) {
        const disp = cit.display_ref_he?.trim() || anchorDisplay.get(ref) || ref;
        ensureBucket(`anchor:${ref}`, disp, ref, disp).memberIds.add(m.maamar_id);
      }
    }

    // 2. Explicit self_refs connecting two loaded maamarim
    for (const sr of m.self_refs ?? []) {
      const targetId = (sr.target_maamar_id ?? "").trim();
      if (targetId === "" || targetId === m.maamar_id || !byId.has(targetId)) continue;
      const sortedPair = [m.maamar_id, targetId].sort();
      const pairKey = `selfref:${sortedPair[0] ?? ""}:${sortedPair[1] ?? ""}`;
      const targetM = byId.get(targetId);
      const disp =
        sr.display_ref_he?.trim() ||
        targetM?.mavo?.opening_anchor?.display_ref_he?.trim() ||
        m.title.header_he;
      const bucket = ensureBucket(pairKey, disp);
      bucket.memberIds.add(m.maamar_id);
      bucket.memberIds.add(targetId);
      bucket.explicitSelfRefPairs.add(`${m.maamar_id}=>${targetId}`);
    }
  }

  // Build explicit self_ref lookup across all loaded maamarim
  const allSelfRefPairs = new Set<string>();
  for (const m of maamarim) {
    for (const sr of m.self_refs ?? []) {
      if (sr.target_maamar_id && sr.target_maamar_id !== m.maamar_id) {
        allSelfRefPairs.add(`${m.maamar_id}=>${sr.target_maamar_id}`);
      }
    }
  }

  const groups: CrossYearGroup[] = [];
  const seenMemberSignatures = new Set<string>();

  for (const [key, bucket] of candidateBuckets.entries()) {
    if (bucket.memberIds.size < 2) continue;

    const memberRows = [...bucket.memberIds]
      .map((id) => rowById.get(id))
      .filter((r): r is Omit<CrossYearRow, "sharedAnchorRefs" | "uniqueAnchorRefs"> => r !== undefined);
    const distinctYears = new Set(memberRows.map((r) => r.yearNum));
    const sectionIds = [...new Set(memberRows.map((r) => r.sectionId))];
    const bridgeHit = detectGroupCalendarBridge(sectionIds);

    // Require either >= 2 distinct years OR a Parsha <-> Moed calendar bridge
    if (distinctYears.size < 2 && !bridgeHit.isBridge) continue;

    const sig = [...bucket.memberIds].sort().join("|");
    if (seenMemberSignatures.has(sig)) continue;
    seenMemberSignatures.add(sig);

    // Sort chronologically to construct evolution + self_ref edges
    const sorted = [...memberRows].sort((a, b) =>
      a.yearNum !== b.yearNum ? a.yearNum - b.yearNum : a.sequenceInYear - b.sequenceInYear,
    );
    const edges: CrossYearEvolutionEdge[] = [];
    const seenEdge = new Set<string>();

    for (const a of sorted) {
      for (const b of sorted) {
        if (a.maamarId === b.maamarId) continue;
        if (allSelfRefPairs.has(`${a.maamarId}=>${b.maamarId}`)) {
          const ek = `${a.maamarId}=>${b.maamarId}:explicit_self_ref`;
          if (!seenEdge.has(ek)) {
            seenEdge.add(ek);
            edges.push({
              fromMaamarId: a.maamarId,
              toMaamarId: b.maamarId,
              kind: "explicit_self_ref",
              strokeStyle: "solid_gold",
              verified: true,
              sharedAnchors: bucket.anchorRef !== undefined ? [bucket.anchorRef] : [],
            });
          }
        }
      }
    }

    for (let i = 0; i + 1 < sorted.length; i++) {
      const prev = sorted[i];
      const next = sorted[i + 1];
      if (prev === undefined || next === undefined) continue;
      const pairBridge = detectCalendarBridgePair(prev.sectionId, next.sectionId);
      const kind: CrossYearEvolutionKind = pairBridge.isBridge
        ? "calendar_bridge"
        : prev.historicalEra !== next.historicalEra && next.historicalEra === "wwi_refugee_lodz"
          ? "shifts_wartime_emphasis"
          : "shared_anchor_revisit";
      const ek = `${prev.maamarId}=>${next.maamarId}:${kind}`;
      if (!seenEdge.has(ek)) {
        seenEdge.add(ek);
        edges.push({
          fromMaamarId: prev.maamarId,
          toMaamarId: next.maamarId,
          kind,
          strokeStyle: resolveStrokeStyle(kind, false),
          verified: false,
          sharedAnchors: bucket.anchorRef !== undefined ? [bucket.anchorRef] : [],
        });
      }
    }

    const slug = key.replace(/[^a-zA-Z0-9_-]+/g, "-").slice(0, 64);
    const grp = buildFinalizedGroup({
      groupId: `cy-${slug}`,
      titleHe: bucket.titleHe,
      ...(bucket.anchorRef !== undefined ? { anchorRef: bucket.anchorRef } : {}),
      ...(bucket.anchorDisplayHe !== undefined ? { anchorDisplayHe: bucket.anchorDisplayHe } : {}),
      explicitCalendarBridge: bridgeHit.isBridge,
      rawRows: sorted,
      rawEdges: edges,
    });
    if (grp !== null) groups.push(grp);
  }

  return finalizeCompiledMatrix("2.0.0-fallback", undefined, groups);
}

/* --------------------------------------------------------------------------
   7. River Era Bucketing, Filtering & Active-Maamar Sibling Lookup
   -------------------------------------------------------------------------- */

export interface RiverPositionedRow {
  readonly row: CrossYearRow;
  /** `0` = right edge (`5670`), `100` = left edge (`5686`). */
  readonly rtlPositionPct: number;
  /** Vertical lane index (`0, 1, ...`) when multiple maamarim share the same year. */
  readonly laneIndex: number;
}

export interface CrossYearEraBucket {
  readonly era: HistoricalEraId;
  readonly meta: HistoricalEraBandMeta;
  readonly startPct: number;
  readonly endPct: number;
  readonly rows: readonly RiverPositionedRow[];
}

/**
 * Bucket a `CrossYearGroup`'s rows into the 3 RTL historical era bands
 * (`pre_wwi_sochatchov` -> `wwi_refugee_lodz` -> `post_wwi_poland_otwock`)
 * with precomputed RTL percentage coordinates for SVG River rendering.
 */
export function bucketGroupRowsByEra(
  group: CrossYearGroup,
): readonly CrossYearEraBucket[] {
  const byEra: Record<HistoricalEraId, CrossYearRow[]> = {
    pre_wwi_sochatchov: [],
    wwi_refugee_lodz: [],
    post_wwi_poland_otwock: [],
  };
  for (const row of group.rows) {
    byEra[row.historicalEra].push(row);
  }

  return HISTORICAL_ERA_BANDS.map((meta) => {
    const eraRows = byEra[meta.id];
    const yearLaneCounters = new Map<number, number>();
    const positioned: RiverPositionedRow[] = eraRows.map((row) => {
      const lane = yearLaneCounters.get(row.yearNum) ?? 0;
      yearLaneCounters.set(row.yearNum, lane + 1);
      return {
        row,
        rtlPositionPct: computeRtlYearPositionPct(row.yearNum),
        laneIndex: lane,
      };
    });
    return {
      era: meta.id,
      meta,
      startPct: computeRtlYearPositionPct(meta.yearStart),
      endPct: computeRtlYearPositionPct(meta.yearEnd),
      rows: positioned,
    };
  });
}

export interface CrossYearFilterOptions {
  readonly sectionId?: string | undefined;
  readonly calendarBridgeOnly?: boolean | undefined;
  readonly calendarBridgeFamilyId?: string | undefined;
  readonly era?: HistoricalEraId | undefined;
  readonly minYears?: number | undefined;
  readonly query?: string | undefined;
}

/** Filter compiled cross-year groups by section, calendar bridge, era, year count, or text query. */
export function filterCrossYearGroups(
  matrix: CompiledCrossYearMatrix,
  filters?: CrossYearFilterOptions,
): readonly CrossYearGroup[] {
  if (filters === undefined) return matrix.groups;
  const secFilter = (filters.sectionId ?? "").trim().toLowerCase();
  const famFilter = (filters.calendarBridgeFamilyId ?? "").trim().toLowerCase();
  const qNorm = stripNikudStr(filters.query ?? "").trim().toLowerCase();
  const minYears = filters.minYears ?? 0;

  return matrix.groups.filter((g) => {
    if (filters.calendarBridgeOnly === true && !g.isCalendarBridge) return false;
    if (famFilter !== "" && (g.calendarBridgeFamilyId ?? "").toLowerCase() !== famFilter) {
      return false;
    }
    if (secFilter !== "" && !g.sectionIds.some((s) => s.toLowerCase() === secFilter)) {
      return false;
    }
    if (filters.era !== undefined && !g.erasSpanned.includes(filters.era)) {
      return false;
    }
    if (minYears > 0) {
      const distinctYears = new Set(g.rows.map((r) => r.yearNum)).size;
      if (distinctYears < minYears) return false;
    }
    if (qNorm !== "") {
      const haystack = stripNikudStr(
        [
          g.titleHe,
          g.anchorRef ?? "",
          g.anchorDisplayHe ?? "",
          g.calendarBridgeLabelHe ?? "",
          ...g.rows.flatMap((r) => [
            r.titleHe,
            r.yearHe,
            r.openingCatalystHe,
            r.kushyaHe,
            r.coreYesodHe,
            r.avodahHe,
          ]),
        ].join(" "),
      ).toLowerCase();
      if (!haystack.includes(qNorm)) return false;
    }
    return true;
  });
}

export interface CrossYearSiblingEntry {
  readonly maamarId: string;
  readonly titleHe: string;
  readonly sectionId: string;
  readonly yearNum: number;
  readonly yearHe: string;
  readonly historicalEra: HistoricalEraId;
  readonly groupId: string;
  readonly groupTitleHe: string;
  readonly isCalendarBridge: boolean;
  readonly relationKind: CrossYearEvolutionKind;
  readonly strokeStyle: RiverEdgeStrokeStyle;
}

export interface CrossYearSiblingsSummary {
  readonly maamarId: string;
  readonly totalSiblingCount: number;
  readonly primaryGroupId?: string;
  readonly groups: readonly CrossYearGroup[];
  readonly siblings: readonly CrossYearSiblingEntry[];
}

/**
 * Look up all cross-year sibling discourses for an active `maamarId` so
 * `SeferReader` can display a subtle header/margin badge (`עוד שנים על מקור זה (N)`)
 * and jump directly into the comparative matrix focused on `primaryGroupId`.
 */
export function getCrossYearSiblingsForMaamar(
  matrix: CompiledCrossYearMatrix,
  maamarId: string,
): CrossYearSiblingsSummary {
  const groupIds = matrix.groupIdsByMaamar.get(maamarId) ?? [];
  const groups: CrossYearGroup[] = [];
  const siblingById = new Map<string, CrossYearSiblingEntry>();

  for (const gid of groupIds) {
    const grp = matrix.groupById.get(gid);
    if (grp === undefined) continue;
    groups.push(grp);

    for (const row of grp.rows) {
      if (row.maamarId === maamarId) continue;

      const matchingEdge = grp.evolutionEdges.find(
        (e) =>
          (e.fromMaamarId === maamarId && e.toMaamarId === row.maamarId) ||
          (e.fromMaamarId === row.maamarId && e.toMaamarId === maamarId),
      );
      const relationKind: CrossYearEvolutionKind =
        matchingEdge?.kind ??
        (grp.isCalendarBridge ? "calendar_bridge" : "shared_anchor_revisit");
      const strokeStyle: RiverEdgeStrokeStyle =
        matchingEdge?.strokeStyle ?? resolveStrokeStyle(relationKind, false);

      const existing = siblingById.get(row.maamarId);
      // Prefer explicit_self_ref or verified relation when a sibling appears in multiple groups
      if (
        existing === undefined ||
        (existing.relationKind !== "explicit_self_ref" && relationKind === "explicit_self_ref")
      ) {
        siblingById.set(row.maamarId, {
          maamarId: row.maamarId,
          titleHe: row.titleHe,
          sectionId: row.sectionId,
          yearNum: row.yearNum,
          yearHe: row.yearHe,
          historicalEra: row.historicalEra,
          groupId: grp.groupId,
          groupTitleHe: grp.titleHe,
          isCalendarBridge: grp.isCalendarBridge,
          relationKind,
          strokeStyle,
        });
      }
    }
  }

  const siblings = [...siblingById.values()].sort((a, b) => {
    const yd = a.yearNum - b.yearNum;
    return yd !== 0 ? yd : a.maamarId.localeCompare(b.maamarId);
  });

  const primaryGroupId = groups[0]?.groupId;
  return {
    maamarId,
    totalSiblingCount: siblings.length,
    ...(primaryGroupId !== undefined ? { primaryGroupId } : {}),
    groups,
    siblings,
  };
}
