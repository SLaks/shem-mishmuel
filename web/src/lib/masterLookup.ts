/**
 * Pure, zero-DOM matcher mapping Hebrew/English author, master, and work labels
 * to canonical `master_id` entries in `data/indexes/era_and_lineage.json`.
 *
 * Designed to avoid false positives on unrelated scholars sharing a city/title
 * (e.g. Maggid of Dubno / Kozhnitz, R' Tzaddok HaKohen, R' Yaakov Leiner).
 */

import type { DynastyMasterNode, EraAndLineageDocument } from "./biureiMusagim.ts";

const NIKUD_AND_CANTILLATION_RE = /[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]/g;
const QUOTES_RE = /["״׳'`]+/g;
const PUNCT_RE = /[.,;:()[\]{}/\\–—\u05BE\u05C0\u05C3\u05C6-]+/g;

export function normalizeHebrewLookupKey(raw: string): string {
  return raw
    .replace(NIKUD_AND_CANTILLATION_RE, "")
    .replace(QUOTES_RE, "")
    .replace(PUNCT_RE, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

interface MasterAliasRule {
  readonly masterId: string;
  readonly phrases: readonly string[];
}

/**
 * High-precision alias phrases (pre-normalized: no quotes, nikud, or hyphens).
 * Ordered most-specific first so e.g. `אבני נזר` wins before broader checks.
 */
const MASTER_ALIAS_RULES: readonly MasterAliasRule[] = [
  {
    masterId: "shem_mishmuel",
    phrases: [
      "השם משמואל",
      "שם משמואל",
      "רבי שמואל בורנשטיין",
      "ר שמואל בורנשטיין",
      "shem mishmuel",
      "shmuel bornsztain",
    ],
  },
  {
    masterId: "avnei_nezer",
    phrases: [
      "האבני נזר",
      "אבני נזר",
      "אגלי טל",
      "נאות הדשא",
      "רבי אברהם בורנשטיין",
      "ר אברהם בורנשטיין",
      "avnei nezer",
      "avraham bornsztain",
      "eglei tal",
    ],
  },
  {
    masterId: "sfas_emes",
    phrases: [
      "השפת אמת",
      "שפת אמת",
      "רבי יהודה אריה לייב אלתר",
      "רבי יהודה אריה ליב אלתר",
      "רבי יהודה אריה לייב מגור",
      "רבי יהודה אריה ליב מגור",
      "sfas emes",
      "sefat emet",
      "yehudah aryeh leib",
    ],
  },
  {
    masterId: "chiddushei_harim",
    phrases: [
      "חידושי הרים",
      "חידושי הרימ",
      "רבי יצחק מאיר אלתר",
      "רבי יצחק מאיר מגור",
      "chiddushei harim",
      "yitzchak meir of ger",
      "yitzchak meir alter",
    ],
  },
  {
    masterId: "mei_hashiloach",
    phrases: [
      "מי השילוח",
      "מי השלוח",
      "רבי מרדכי יוסף ליינר",
      "רבי מרדכי יוסף מאיזביצה",
      "רבי מרדכי יוסף מאיזביצא",
      "mei hashiloach",
      "mordechai yosef of izhbitz",
      "mordechai yosef leiner",
    ],
  },
  {
    masterId: "kotzker_rebbe",
    phrases: [
      "הרבי מקוצק",
      "רבי מנחם מנדל מקוצק",
      "רבי מנחם מנדל מקאצק",
      "השרף מקוצק",
      "אמת ואמונה קוצק",
      "אהל תורה",
      "kotzker rebbe",
      "menachem mendel of kotzk",
    ],
  },
  {
    masterId: "simcha_bunim",
    phrases: [
      "רבי שמחה בונים",
      "ר שמחה בונים",
      "שמחה בונים מפשיסחא",
      "שמחה בונם מפשיסחא",
      "קול שמחה",
      "simcha bunim",
    ],
  },
  {
    masterId: "yehudi_hakadosh",
    phrases: [
      "היהודי הקדוש",
      "תפארת היהודי",
      "רבי יעקב יצחק מפשיסחא",
      "רבי יעקב יצחק מפשיסחה",
      "yehudi hakadosh",
    ],
  },
  {
    masterId: "chozeh_lublin",
    phrases: [
      "החוזה מלובלין",
      "חוזה מלובלין",
      "זאת זכרון",
      "זכרון זאת",
      "רבי יעקב יצחק הורוביץ",
      "chozeh of lublin",
      "seer of lublin",
    ],
  },
  {
    masterId: "maggid_mezritch",
    phrases: [
      "המגיד ממזריטש",
      "מגיד ממזריטש",
      "המגיד ממעזריטש",
      "מגיד ממעזריטש",
      "מגיד דבריו ליעקב",
      "רבי דב בער ממזריטש",
      "רבי דוב בער ממזריטש",
      "maggid of mezeritch",
      "maggid of mezritch",
    ],
  },
  {
    masterId: "besht",
    phrases: [
      "הבעל שם טוב",
      "בעל שם טוב",
      "הבעשט",
      "בעשט",
      "כתר שם טוב",
      "baal shem tov",
      "besht",
    ],
  },
  {
    masterId: "maharal",
    phrases: [
      "מהרל מפראג",
      "המהרל מפראג",
      "מהרל",
      "המהרל",
      "רבי יהודה ליווא",
      "רבי יהודה ליוואי",
      "גור אריה",
      "גבורות ה",
      "נצח ישראל",
      "maharal of prague",
      "maharal",
    ],
  },
  {
    masterId: "arizal",
    phrases: [
      "האריזל",
      "אריזל",
      "הארי הקדוש",
      "רבי יצחק לוריא",
      "arizal",
      "isaac luria",
    ],
  },
];

// Exclude compound multi-master attribution labels so a single card isn't ambiguous
const AMBIGUOUS_MULTI_MASTER_MARKERS = ["והמגיד", "and the maggid", "והבעשט"];

function containsWordPhrase(haystack: string, phrase: string): boolean {
  if (haystack === phrase) return true;
  const paddedHay = ` ${haystack} `;
  const paddedPhrase = ` ${phrase} `;
  return paddedHay.includes(paddedPhrase);
}

/**
 * Resolve all canonical dynasty `master_id`s mentioned in a label (including
 * compound attributions such as `"הבעל שם טוב והמגיד ממזריטש"`).
 */
export function resolveAllMasterIdsForText(
  raw: string | undefined | null,
): readonly string[] {
  if (raw === undefined || raw === null) return [];
  const norm = normalizeHebrewLookupKey(raw);
  if (norm === "") return [];
  if (
    norm.includes("מהרשא") ||
    norm.includes("צדוק") ||
    norm.includes("יעקב ליינר") ||
    norm.includes("שני לוחות הברית") ||
    norm.includes("שלה")
  ) {
    return [];
  }
  // Handle attached Hebrew conjunctive vav (`והבעשט`, `והמגיד`, `והבעל שם טוב`)
  // without ASCII `\b` (which does not match Hebrew letters in ECMAScript RegExp).
  const expandedNorm = ` ${norm} `
    .replace(/ והבעשט(?= )/g, " הבעשט")
    .replace(/ והמגיד(?= )/g, " המגיד")
    .replace(/ והבעל שם טוב(?= )/g, " הבעל שם טוב")
    .trim();

  const found: string[] = [];
  const seen = new Set<string>();
  for (const rule of MASTER_ALIAS_RULES) {
    if (seen.has(rule.masterId)) continue;
    for (const phrase of rule.phrases) {
      if (containsWordPhrase(expandedNorm, phrase)) {
        seen.add(rule.masterId);
        found.push(rule.masterId);
        break;
      }
    }
  }
  return found;
}

/**
 * Resolve a raw Hebrew or English author/master label to its single `master_id`
 * in `era_and_lineage.json`, or `null` when unmatched or ambiguous.
 */
export function resolveMasterIdForText(raw: string | undefined | null): string | null {
  if (raw === undefined || raw === null) return null;
  const norm = normalizeHebrewLookupKey(raw);
  if (norm === "") return null;

  for (const marker of AMBIGUOUS_MULTI_MASTER_MARKERS) {
    if (norm.includes(marker)) return null;
  }

  // Guard against matching unrelated Maharal-like tokens, non-dynasty Lubliners, or Shelah/Mishnah commentaries
  if (
    norm.includes("מהרשא") ||
    norm.includes("צדוק") ||
    norm.includes("יעקב ליינר") ||
    norm.includes("שני לוחות הברית") ||
    norm.includes("שלה")
  ) {
    return null;
  }

  for (const rule of MASTER_ALIAS_RULES) {
    for (const phrase of rule.phrases) {
      if (containsWordPhrase(norm, phrase)) {
        return rule.masterId;
      }
    }
  }
  return null;
}

/**
 * Resolve a `DynastyMasterNode` from `EraAndLineageDocument` for any author/master label.
 */
export function findMasterForText(
  doc: EraAndLineageDocument | undefined | null,
  raw: string | undefined | null,
): DynastyMasterNode | null {
  if (doc === undefined || doc === null) return null;
  const masterId = resolveMasterIdForText(raw);
  if (masterId === null) return null;
  return doc.masters.find((m) => m.master_id === masterId) ?? null;
}
