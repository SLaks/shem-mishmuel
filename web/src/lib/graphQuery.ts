/**
 * Zero-Dependency Knowledge-Graph Query & Traversal Engine (`graphQuery.ts`).
 *
 * Operates over `data/indexes/graph_topology.json` (integer-indexed compact
 * topology) and/or loaded `Maamar` shards to power five anti-hairball views:
 *   1. 4-Quadrant Typed Compass Ego-Graph (`top`, `right`, `left`, `bottom`)
 *   2. IDF-Penalized Shortest-Path Bridge (top `k=3` 2-to-4-hop loopless paths
 *      penalizing high-DF mega-hubs via `1 / log(1 + N / df)`)
 *   3. Scite-Style Source Reverse-Explorer (intent tallies + `angle_id` clusters)
 *   4. Multi-Hop Citation Genealogy Tree (`Tier 1..7` with dotted ghost nodes for
 *      `cited_via`, `quoted_in_witnesses`, and `unresolved_source_id`)
 *   5. Intra-Maamar Argument Blueprint DAG (`Opening -> Kushya -> Mashal/Makor ->
 *      Yesod -> Tirutz -> Avodah` with `Kushya -> Tirutz` tethers & Kinyan veil flags)
 */

import type {
  Citation,
  CitationChainNode,
  GraphDocument,
  Maamar,
  SourceLocus,
} from "../types/corpus.ts";
import { isSourceTextUnavailable } from "../utils/format.ts";
import { profileMaamarDifficulty } from "./readingLens.ts";

/* --------------------------------------------------------------------------
   1. Shared Graph Types, Scite Intents, Chronology Tiers & Topology Compiler
   -------------------------------------------------------------------------- */

export type ChronologyTier = 1 | 2 | 3 | 4 | 5 | 6 | 7;

export type GraphNodeKind =
  | "Maamar"
  | "CanonicalSource"
  | "Work"
  | "Author"
  | "ChassidicCourt"
  | "InterpretiveAngle"
  | "Topic"
  | "Kushya"
  | "Motif"
  | "Mashal"
  | "HalachaBridge";

export type SciteCitationIntent =
  | "quotes_verbatim_corroboration"
  | "extracts_verbal_diyuk"
  | "targets_with_kushya"
  | "resolves_contradiction_with"
  | "echoes_without_naming"
  | "transmits_via_intermediary"
  | "qualifies_scope"
  | "reinterprets_baal_drush"
  | "reinterprets_or_supports";

export const ALL_SCITE_INTENTS: readonly SciteCitationIntent[] = [
  "quotes_verbatim_corroboration",
  "extracts_verbal_diyuk",
  "targets_with_kushya",
  "resolves_contradiction_with",
  "echoes_without_naming",
  "transmits_via_intermediary",
  "qualifies_scope",
  "reinterprets_baal_drush",
  "reinterprets_or_supports",
];

export const SCITE_INTENT_LABELS: Readonly<
  Record<SciteCitationIntent, { readonly labelHe: string; readonly labelEn: string }>
> = {
  quotes_verbatim_corroboration: {
    labelHe: "סיוע והבאת לשון",
    labelEn: "Verbatim Corroboration",
  },
  extracts_verbal_diyuk: {
    labelHe: "דיוק בלשון",
    labelEn: "Verbal Diyuk",
  },
  targets_with_kushya: {
    labelHe: "מוקד קושיא",
    labelEn: "Targets with Kushya",
  },
  resolves_contradiction_with: {
    labelHe: "יישוב סתירה",
    labelEn: "Resolves Contradiction",
  },
  echoes_without_naming: {
    labelHe: "הרמזה סמויה",
    labelEn: "Implicit Allusion",
  },
  transmits_via_intermediary: {
    labelHe: "מסירה מתווכת",
    labelEn: "Via Intermediary",
  },
  qualifies_scope: {
    labelHe: "מסייג ומגדיר",
    labelEn: "Qualifies Scope",
  },
  reinterprets_baal_drush: {
    labelHe: "דרוש חסידי מחודש",
    labelEn: "Chassidic Reinterpretation",
  },
  reinterprets_or_supports: {
    labelHe: "דרוש וביסוס",
    labelEn: "Expounds & Supports",
  },
};

export type TypedScholarlyPredicate =
  | "resolves_tension"
  | "builds_on_avnei_nezer"
  | "extends_maharal"
  | "transfers_halachic_operator"
  | "reinterprets_pasuk_via"
  | "contrasts_with"
  | "co_develops"
  | "evolves_into";

export const TYPED_SCHOLARLY_PREDICATES: readonly TypedScholarlyPredicate[] = [
  "resolves_tension",
  "builds_on_avnei_nezer",
  "extends_maharal",
  "transfers_halachic_operator",
  "reinterprets_pasuk_via",
  "contrasts_with",
  "co_develops",
  "evolves_into",
];

export type GraphEdgeKind =
  | SciteCitationIntent
  | TypedScholarlyPredicate
  | "parallel_iyun"
  | "parallel_ayen_od"
  | "self_ref"
  | "cross_year_evolution"
  | "calendar_bridge"
  | "work_lineage"
  | "author_of"
  | "court_member"
  | "interprets_via_angle"
  | "angle_on_source"
  | "expounds_angle"
  | "kushya_anchors_source"
  | "motif_witness"
  | "shares_topic"
  | "raises_kushya"
  | "shares_motif"
  | "uses_mashal"
  | "halacha_bridge";

export interface GraphNode {
  readonly idx: number;
  readonly id: string;
  readonly kind: GraphNodeKind;
  readonly labelHe: string;
  readonly df: number;
  readonly year?: number;
  readonly sequenceInYear?: number;
  readonly tier?: ChronologyTier;
  readonly category?: string;
  readonly stream?: string;
  readonly court?: string;
  readonly sectionId?: string;
  readonly sefariaRef?: string;
  readonly centrality: number;
}

export interface GraphEdge {
  readonly sourceIdx: number;
  readonly targetIdx: number;
  readonly kind: GraphEdgeKind;
  /** Precomputed or IDF-derived step weight (`> 0`). */
  readonly weight: number;
  readonly segIndex?: number;
  readonly angleId?: string;
  readonly angleLabelHe?: string;
  readonly verified: boolean;
}

export interface CompiledGraphIndex {
  readonly totalMaamarim: number;
  readonly nodes: readonly GraphNode[];
  readonly edges: readonly GraphEdge[];
  readonly nodeById: ReadonlyMap<string, GraphNode>;
  readonly outgoingByIdx: readonly (readonly GraphEdge[])[];
  readonly incomingByIdx: readonly (readonly GraphEdge[])[];
}

/**
 * Compute the IDF-penalized traversal step cost `1 / log(1 + N / df)`.
 *
 * Rare high-IDF nodes (`df = 1`) yield small step cost (`~0.14–0.18`), whereas
 * ubiquitous mega-hubs (`df -> N`) yield high step cost (`~0.9–1.44`), steering
 * shortest-path search through specific conceptual bridges.
 */
export function computeIdfStepCost(df: number, totalDocs: number): number {
  const safeN = Math.max(1, totalDocs);
  const safeDf = Math.max(1, df);
  const idf = Math.log(1 + safeN / safeDf);
  return idf > 1e-6 ? Number((1 / idf).toFixed(6)) : 10;
}

const CHASSIDUS_LATE_ACHARONIM_STREAMS: ReadonlySet<string> = new Set([
  "acharonim_chassidus",
  "chassidus_acharonim",
  "sochatchov_avnei_nezer",
  "kotzk_gur_peshischa",
  "izhbitz_radzin_lublin",
  "classic_chassidus",
  "chassidus_general",
  "polish_chassidus",
  "ukraine_chassidus",
  "chabad",
  "breslov",
  "litvish_musar",
  "work",
  "author",
  "chassidiccourt",
]);

const EARLY_ACHARON_RE =
  /(maharal|gur aryeh|netzach yisrael|gevurot hashem|tiferet yisrael|chidushei agadot|ner mitzvah|ohr chadash|derech chaim|be'er hagolah|etz chaim|pri etz chaim|shaar ha(?:kavanot|gilgulim|pesukim|yichudim|mitzvot)|arizal|pardes rimmonim|reshit chokhmah|shenei luchot|yefeh to'?ar|alshich|maharsha|kli yakar|or hachaim|shulchan aruch|mizrachi|siftei chachamim|matnot kehunah|מהר["״]ל|גור אריה|נצח ישראל|גבורות|תפארת ישראל|ח?ידושי אגדות|נר מצוו?ה|אור חדש|דרך חיים|באר הגולה|עץ חיים|פרי עץ חיים|שער ה(?:כוונות|גלגולים|פסוקים)|האר["״]י|אריז["״]ל|פרדס רימונים|ראשית חכמה|שני לוחות הברית|של["״]ה|יפה תואר|אלשיך|מהרש["״]א|כלי יקר|אור החיים|שולחן ערוך|מזרחי|שפתי חכמים|מתנות כהונה)/i;

const LATE_ACHARON_CHASSIDUS_RE =
  /(avnei nezer|sefat emet|sfas emes|chidd?ushei harim|peri tzadik|pri tzaddik|mei hashiloach|beit yaakov|kedushat levi|noam elimelech|tanya|likk?utei moharan|tiferet shlomo|ohev yisrael|bnei yissaschar|be'er mayim chaim|arvei nachal|yismach moshe|toldot yaakov yosef|agra dekala|bat ayin|ben yehoyada|aderet eliyahu|arukh hashulchan|mishnah berurah|ba'al shem tov|mareh yechezkel|irin kadishin|sha'ar haemunah|degel machaneh ephraim|meshekh chokhmah|nefesh hachaim|vilna gaon|אבני נזר|שפת אמת|ח?ידושי הרי["״]ם|פרי צדיק|מי השילוח|בית יעקב|קדושת לוי|נועם אלימלך|תניא|ליקוטי מוהר["״]ן|תפארת שלמה|אוהב ישראל|בני יששכר|באר מים חיים|ערבי נחל|ישמח משה|תולדות יעקב יוסף|אגרא דכלה|בת עין|בן יהוידע|אדרת אליהו|ערוך השולחן|משנה ברורה|בעל שם טוב|מראה יחזקאל|עירין קדישין|שער האמונה|דגל מחנה אפרים|משך חכמה|נפש החיים|הגר["״]א|קוצק|פשיסחא|סוכטשוב|סוכוטשוב)/i;

const RISHONIM_OR_LITURGY_RE =
  /(rashi|ramban|rambam|mishneh torah|moreh nevukhim|tosafot|ibn ezra|sforno|radak|rabbeinu bachya|kad hakemach|rashba|ritva|ran\b|rosh\b|rif\b|\btur\b|kuzari|chovot halevavot|sefer hachinukh|abarbanel|ralbag|orchot tzadikim|sefer haikkarim|yalkut shimoni|siddur|machzor|haggadah|selichot|kinot|maoz tzur|al hanissim|piyut|zemirot|yotzer|רש["״]י|רמב["״]ן|רמב["״]ם|משנה תורה|מורה נבוכים|תוספות|אבן עזרא|ספורנו|רד["״]ק|רבינו בחיי|כד הקמח|רשב["״]א|ריטב["״]א|כוזרי|חובות הלבבות|ספר החינוך|אברבנאל|רלב["״]ג|אורחות צדיקים|ספר העיקרים|ילקוט שמעוני|סידור|מחזור|הגדה|סליחות|קינות|מעוז צור|על הניסים|פיוט|זמירות|יוצרות)/i;

const ZOHAR_RE =
  /(zohar|tikk?unei|sefer yetzirah|bahir|זוהר|זוה["״]ק|תיקוני|ספר יצירה|ספר הבהיר)/i;

const CHAZAL_RE =
  /(rabbah|midrash|tanchuma|sifre|sifra|mekhilta|pesikta|pirkei derabbi eliezer|tanna debe eliyahu|avot derabbi natan|mishnah|tosefta|yerushalmi|pirkei avot|\b(?:berakhot|shabbat|eruvin|pesachim|yoma|sukkah|beitzah|rosh hashanah|taanit|megillah|moed katan|chagigah|yevamot|ketubot|nedarim|nazir|sotah|gittin|kiddushin|bava kamma|bava metzia|bava batra|sanhedrin|makkot|shevuot|avodah zarah|horayot|zevachim|menachot|chullin|bekhorot|arakhin|temurah|keritot|meilah|tamid|niddah)\b|רבה|מדרש|תנחומא|ספרי|ספרא|מכילתא|פסיקתא|פרקי דרבי אליעזר|תנא דבי אליהו|משנה|תוספתא|ירושלמי|גמרא|תלמוד|\b(?:ברכות|שבת|עירובין|פסחים|יומא|סוכה|ביצה|תענית|מגילה|חגיגה|יבמות|כתובות|נדרים|נזיר|סוטה|גיטין|קידושין|בבא קמא|בבא מציעא|בבא בתרא|סנהדרין|מכות|שבועות|עבודה זרה|הוריות|זבחים|מנחות|חולין|בכורות|ערכין|תמורה|כריתות|מעילה|תמיד|נדה)\b)/i;

const TANAKH_RE =
  /^(?:genesis|exodus|leviticus|numbers|deuteronomy|joshua|judges|i+\s+samuel|i+\s+kings|isaiah|jeremiah|ezekiel|hosea|joel|amos|obadiah|jonah|micah|nahum|habakkuk|zephaniah|haggai|zechariah|malachi|psalms|proverbs|job|song of songs|ruth|lamentations|ecclesiastes|esther|daniel|ezra|nehemiah|i+\s+chronicles|בראשית|שמות|ויקרא|במדבר|דברים|יהושע|שופטים|שמואל|מלכים|ישעיהו?|ירמיהו?|יחזקאל|הושע|יואל|עמוס|עובדיה|יונה|מיכה|נחום|חבקוק|צפניה|חגי|זכריה|מלאכי|תהי?לים|משלי|איוב|שיר השירים|רות|איכה|קהלת|אסתר|דניאל|עזרא|נחמיה|דברי הימים)\b/i;

function inferTierFromRefOrLabel(combinedText: string, primaryRef: string): ChronologyTier | null {
  const ref = primaryRef.trim();
  const text = combinedText.trim();
  if (!ref && !text) return null;

  if (/shem mishmuel|שם משמואל/i.test(text)) return 7;
  // Check later commentaries/chassidic masters before underlying biblical/talmudic book names
  if (LATE_ACHARON_CHASSIDUS_RE.test(text)) return 6;
  if (EARLY_ACHARON_RE.test(text)) return 5;
  if (RISHONIM_OR_LITURGY_RE.test(text)) return 4;
  if (ZOHAR_RE.test(text)) return 3;
  if (CHAZAL_RE.test(text)) return 2;
  if (TANAKH_RE.test(ref) || TANAKH_RE.test(text)) return 1;
  return null;
}

/**
 * Infer `ChronologyTier` (`1..7`) from a corpus category, intellectual stream,
 * Sefaria ref, or optional Hebrew display/author label.
 */
export function inferChronologyTier(
  categoryOrKind: string | undefined,
  sefariaRef?: string,
  displayOrAuthorHe?: string,
): ChronologyTier {
  const cat = (categoryOrKind || "").trim().toLowerCase();
  const combinedText = [sefariaRef ?? "", displayOrAuthorHe ?? ""].filter(Boolean).join(" ");

  if (cat === "shem_mishmuel" || cat === "maamar") return 7;
  if (cat === "tanach") return 1;
  if (
    cat === "bavli" ||
    cat === "yerushalmi" ||
    cat === "mishnah_tosefta" ||
    cat === "midrash_aggadah" ||
    cat === "midrash_halacha"
  ) {
    if (/yalkut shimoni|ילקוט שמעוני/i.test(combinedText)) return 4;
    return 2;
  }
  if (cat === "zohar_kabbalah") {
    if (EARLY_ACHARON_RE.test(combinedText)) return 5;
    return 3;
  }
  if (cat === "rishonim" || cat === "liturgy") return 4;
  if (cat === "maharal" || cat === "early_acharonim") return 5;
  if (CHASSIDUS_LATE_ACHARONIM_STREAMS.has(cat)) {
    // Early Acharonim (Or HaChaim, Shelah, Shulchan Aruch, Alshich, Maharsha) resolve to Tier 5
    if (
      (cat === "acharonim_chassidus" || cat === "chassidus_acharonim") &&
      EARLY_ACHARON_RE.test(combinedText)
    ) {
      return 5;
    }
    // Allow explicit work-level override only when the node kind is generic `"work"`
    if (cat === "work") {
      const refTier = inferTierFromRefOrLabel(combinedText, sefariaRef ?? "");
      if (refTier !== null) return refTier;
    }
    return 6;
  }
  if (cat === "kabbalah_rishonim") {
    const refTier = inferTierFromRefOrLabel(combinedText, sefariaRef ?? "");
    return refTier ?? 4;
  }

  const refTier = inferTierFromRefOrLabel(combinedText, sefariaRef ?? "");
  if (refTier !== null) return refTier;

  return 7;
}

export const CHRONOLOGY_TIER_LABELS: Readonly<
  Record<ChronologyTier, { readonly labelHe: string; readonly labelEn: string }>
> = {
  1: { labelHe: "תנ״ך", labelEn: "Tanakh" },
  2: { labelHe: "חז״ל", labelEn: "Chazal (Talmud & Midrash)" },
  3: { labelHe: "זוהר", labelEn: "Zohar" },
  4: { labelHe: "ראשונים", labelEn: "Rishonim & Liturgy" },
  5: { labelHe: "מהר״ל / האר״י", labelEn: "Maharal / Arizal" },
  6: { labelHe: "חסידות / אבני נזר", labelEn: "Chassidus / Avnei Nezer" },
  7: { labelHe: "שם משמואל", labelEn: "Shem MiShmuel" },
};

export const GENEALOGY_TIER_LABELS_HE: Readonly<Record<ChronologyTier, string>> = {
  1: CHRONOLOGY_TIER_LABELS[1].labelHe,
  2: CHRONOLOGY_TIER_LABELS[2].labelHe,
  3: CHRONOLOGY_TIER_LABELS[3].labelHe,
  4: CHRONOLOGY_TIER_LABELS[4].labelHe,
  5: CHRONOLOGY_TIER_LABELS[5].labelHe,
  6: CHRONOLOGY_TIER_LABELS[6].labelHe,
  7: CHRONOLOGY_TIER_LABELS[7].labelHe,
};

/** Full formatted Hebrew tier badge string (`T1 תנ״ך` .. `T7 שם משמואל`). */
export function formatGenealogyTierTag(tier: ChronologyTier): string {
  return `T${String(tier)} ${GENEALOGY_TIER_LABELS_HE[tier]}`;
}

export interface LineageGenealogyNodeView {
  readonly id: string;
  readonly tier: ChronologyTier;
  readonly tierLabelHe: string;
  readonly displayHe: string;
  readonly isGhost: boolean;
  readonly nodeKind?: "CanonicalSource" | "Work" | "Maamar" | undefined;
  readonly maamarId?: string | undefined;
  readonly segIndex?: number | undefined;
  readonly sefariaRef?: string | undefined;
  readonly workLabelHe?: string | undefined;
  readonly authorHe?: string | undefined;
  readonly oneLineNoteHe?: string | undefined;
  readonly children: readonly LineageGenealogyNodeView[];
}

/**
 * Pure, DOM-free builder turning `graphDoc.lineage_triads` into Tier 1..7
 * genealogy trees with accurate chronology tiering via `inferChronologyTier()`.
 */
export function buildLineageTriadGenealogyRoots(
  graphDoc: GraphDocument | null,
  options?: {
    readonly query?: string | undefined;
    readonly matchFilter?: ((fields: readonly string[], query: string) => boolean) | undefined;
    readonly formatRef?: ((sefariaRef?: string, displayHe?: string) => string) | undefined;
  },
): readonly LineageGenealogyNodeView[] {
  if (graphDoc === null) return [];
  const q = (options?.query ?? "").trim();
  const formatRef =
    options?.formatRef ??
    ((sefariaRef?: string, displayHe?: string): string =>
      (displayHe ?? "").trim() || (sefariaRef ?? "").trim());
  const matchFilter =
    options?.matchFilter ??
    ((fields: readonly string[], query: string): boolean => {
      const low = query.toLowerCase();
      return fields.some((f) => f.toLowerCase().includes(low));
    });

  const roots: LineageGenealogyNodeView[] = [];
  for (const trd of graphDoc.lineage_triads ?? []) {
    if (
      q !== "" &&
      !matchFilter(
        [
          trd.title_he,
          ...(trd.root_nodes ?? []).map((r) => r.display_ref_he ?? r.target_sefer_he ?? ""),
          ...(trd.avnei_nezer_nodes ?? []).map((a) => a.display_ref_he ?? a.target_sefer_he ?? ""),
        ],
        q,
      )
    ) {
      continue;
    }

    const smLeaf: LineageGenealogyNodeView = {
      id: `gen-sm-${trd.triad_id}`,
      tier: 7,
      tierLabelHe: GENEALOGY_TIER_LABELS_HE[7],
      displayHe: trd.title_he,
      isGhost: false,
      nodeKind: "Maamar",
      maamarId: trd.maamar_id,
      authorHe: "שם משמואל",
      children: [],
    };

    const anNodes: LineageGenealogyNodeView[] =
      (trd.avnei_nezer_nodes?.length ?? 0) > 0
        ? (trd.avnei_nezer_nodes ?? []).slice(0, 2).map((an, idx) => ({
            id: `gen-an-${trd.triad_id}-${String(idx)}`,
            tier: 6,
            tierLabelHe: GENEALOGY_TIER_LABELS_HE[6],
            displayHe: formatRef(an.sefaria_ref, an.display_ref_he ?? an.target_sefer_he),
            isGhost: an.source_text_available === false,
            nodeKind: an.sefaria_ref !== undefined && an.sefaria_ref !== "" ? "CanonicalSource" : "Work",
            ...(an.sefaria_ref !== undefined && an.sefaria_ref !== ""
              ? { sefariaRef: an.sefaria_ref }
              : {}),
            ...(an.target_sefer_he !== undefined && an.target_sefer_he !== ""
              ? { workLabelHe: an.target_sefer_he }
              : {}),
            authorHe: "אבני נזר",
            ...(an.one_line_note_he !== undefined && an.one_line_note_he !== ""
              ? { oneLineNoteHe: an.one_line_note_he }
              : {}),
            children: idx === 0 ? [smLeaf] : [],
          }))
        : [
            {
              id: `gen-an-ghost-${trd.triad_id}`,
              tier: 6,
              tierLabelHe: "חוליית ביניים משוחזרת",
              displayHe: "מסורת סוכטשוב",
              isGhost: true,
              nodeKind: "Work",
              authorHe: "אבני נזר",
              children: [smLeaf],
            },
          ];

    const firstRoot = trd.root_nodes?.[0];
    const rootLabelHint = [
      firstRoot?.target_sefer_he,
      firstRoot?.display_ref_he,
      firstRoot?.author_he,
    ]
      .filter((s): s is string => typeof s === "string" && s.trim() !== "")
      .join(" ");
    const rootTier: ChronologyTier =
      firstRoot !== undefined
        ? inferChronologyTier(
            firstRoot.intellectual_stream,
            firstRoot.sefaria_ref,
            rootLabelHint,
          )
        : inferChronologyTier(undefined, trd.shared_anchors?.[0], trd.title_he);

    const rootRef = firstRoot?.sefaria_ref ?? trd.shared_anchors?.[0];
    roots.push({
      id: `gen-root-${trd.triad_id}`,
      tier: rootTier,
      tierLabelHe: GENEALOGY_TIER_LABELS_HE[rootTier],
      displayHe:
        firstRoot !== undefined
          ? formatRef(
              firstRoot.sefaria_ref,
              firstRoot.display_ref_he ?? firstRoot.target_sefer_he,
            )
          : (trd.shared_anchors?.[0] ?? trd.title_he),
      isGhost: firstRoot?.source_text_available === false,
      nodeKind: rootRef !== undefined && rootRef !== "" ? "CanonicalSource" : "Work",
      ...(rootRef !== undefined && rootRef !== "" ? { sefariaRef: rootRef } : {}),
      ...(firstRoot?.target_sefer_he !== undefined && firstRoot.target_sefer_he !== ""
        ? { workLabelHe: firstRoot.target_sefer_he }
        : {}),
      ...(firstRoot?.author_he !== undefined && firstRoot.author_he !== ""
        ? { authorHe: firstRoot.author_he }
        : {}),
      ...(firstRoot?.one_line_note_he !== undefined && firstRoot.one_line_note_he !== ""
        ? { oneLineNoteHe: firstRoot.one_line_note_he }
        : {}),
      children: anNodes,
    });
  }
  return roots;
}

const VALID_SCITE_INTENT_SET: ReadonlySet<string> = new Set(ALL_SCITE_INTENTS);

const QUALIFIES_SCOPE_CUE_RE = /(?:דווקא|דוקא|מצמצם|סייג|מסייג|גדר|בחילוק|לאו דווקא|אינו אלא)/;

export type SciteClassifiableCitation = Pick<
  Citation,
  | "citation_mode"
  | "usage_role"
  | "diyuk_check"
  | "cited_via"
  | "quoted_in_witnesses"
  | "verification"
  | "biur_note_he"
  | "angle_label_he"
> & {
  readonly scite_intent?: string | undefined;
};

/**
 * Deterministic Scite-style citation-intent classifier splitting generic `proof_text`
 * into specific rhetorical operations (including Phase 2 `qualifies_scope` and
 * `reinterprets_baal_drush`).
 */
export function classifyCitationSciteIntent(
  cit: SciteClassifiableCitation,
): SciteCitationIntent {
  if (
    typeof cit.scite_intent === "string" &&
    VALID_SCITE_INTENT_SET.has(cit.scite_intent)
  ) {
    return cit.scite_intent as SciteCitationIntent;
  }
  if (cit.citation_mode === "implicit_allusion") {
    return "echoes_without_naming";
  }
  if ((cit.cited_via?.length ?? 0) > 0 || (cit.quoted_in_witnesses?.length ?? 0) > 0) {
    return "transmits_via_intermediary";
  }
  if (cit.usage_role === "kushya_target") {
    return "targets_with_kushya";
  }
  if (cit.usage_role === "resolved_contradiction") {
    return "resolves_contradiction_with";
  }
  if (cit.usage_role === "qualifies_scope") {
    return "qualifies_scope";
  }
  if (cit.usage_role === "reinterprets_baal_drush") {
    return "reinterprets_baal_drush";
  }
  if (cit.usage_role === "diyuk_wording" || cit.diyuk_check?.has_verbal_diyuk === true) {
    return "extracts_verbal_diyuk";
  }
  const conf = cit.verification?.confidence ?? 0;
  const isExact = cit.verification?.status === "verified_exact" || conf >= 0.85;
  if (
    cit.citation_mode === "direct_quote" &&
    isExact &&
    (cit.usage_role === "proof_text" ||
      cit.usage_role === "supporting_illustration" ||
      cit.usage_role === undefined)
  ) {
    return "quotes_verbatim_corroboration";
  }
  const cueText = `${cit.angle_label_he ?? ""} ${cit.biur_note_he ?? ""}`;
  if (cueText.trim() !== "" && QUALIFIES_SCOPE_CUE_RE.test(cueText)) {
    return "qualifies_scope";
  }
  if (cit.citation_mode === "paraphrase" && cit.usage_role === "opening_catalyst") {
    return "reinterprets_baal_drush";
  }
  return "reinterprets_or_supports";
}

function isPlainObj(v: unknown): v is Readonly<Record<string, unknown>> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

const VALID_NODE_KINDS: Readonly<Record<string, GraphNodeKind>> = {
  maamar: "Maamar",
  canonicalsource: "CanonicalSource",
  canonical_source: "CanonicalSource",
  source: "CanonicalSource",
  work: "Work",
  author: "Author",
  chassidiccourt: "ChassidicCourt",
  chassidic_court: "ChassidicCourt",
  court: "ChassidicCourt",
  interpretiveangle: "InterpretiveAngle",
  interpretive_angle: "InterpretiveAngle",
  angle: "InterpretiveAngle",
  topic: "Topic",
  kushya: "Kushya",
  motif: "Motif",
  mashal: "Mashal",
  halachabridge: "HalachaBridge",
  halacha_bridge: "HalachaBridge",
};

function coerceNodeKind(raw: unknown): GraphNodeKind {
  if (typeof raw === "string") {
    const k = VALID_NODE_KINDS[raw.trim().toLowerCase()];
    if (k !== undefined) return k;
  }
  return "CanonicalSource";
}

const VALID_EDGE_KINDS: Readonly<Record<string, GraphEdgeKind>> = {
  quotes_verbatim_corroboration: "quotes_verbatim_corroboration",
  extracts_verbal_diyuk: "extracts_verbal_diyuk",
  targets_with_kushya: "targets_with_kushya",
  resolves_contradiction_with: "resolves_contradiction_with",
  echoes_without_naming: "echoes_without_naming",
  transmits_via_intermediary: "transmits_via_intermediary",
  qualifies_scope: "qualifies_scope",
  reinterprets_baal_drush: "reinterprets_baal_drush",
  reinterprets_or_supports: "reinterprets_or_supports",
  parallel: "parallel_iyun",
  parallels: "parallel_iyun",
  parallel_iyun: "parallel_iyun",
  iyun: "parallel_iyun",
  parallel_ayen_od: "parallel_ayen_od",
  ayen_od: "parallel_ayen_od",
  self_ref: "self_ref",
  self_refs: "self_ref",
  cross_year_evolution: "cross_year_evolution",
  cross_year: "cross_year_evolution",
  calendar_bridge: "calendar_bridge",
  work_lineage: "work_lineage",
  lineage: "work_lineage",
  author_of: "author_of",
  court_member: "court_member",
  shares_topic: "shares_topic",
  topic: "shares_topic",
  raises_kushya: "raises_kushya",
  kushya: "raises_kushya",
  shares_motif: "shares_motif",
  motif: "shares_motif",
  uses_mashal: "uses_mashal",
  mashal: "uses_mashal",
  halacha_bridge: "halacha_bridge",
  interprets_via_angle: "interprets_via_angle",
  angle_on_source: "angle_on_source",
  expounds_angle: "expounds_angle",
  kushya_anchors_source: "kushya_anchors_source",
  motif_witness: "motif_witness",
  resolves_tension: "resolves_tension",
  builds_on_avnei_nezer: "builds_on_avnei_nezer",
  extends_maharal: "extends_maharal",
  transfers_halachic_operator: "transfers_halachic_operator",
  reinterprets_pasuk_via: "reinterprets_pasuk_via",
  contrasts_with: "contrasts_with",
  co_develops: "co_develops",
  evolves_into: "evolves_into",
};

function coerceEdgeKind(raw: unknown): GraphEdgeKind {
  if (typeof raw === "string") {
    const k = VALID_EDGE_KINDS[raw.trim().toLowerCase()];
    if (k !== undefined) return k;
  }
  return "reinterprets_or_supports";
}

function isDeterministicVerifiedEdgeKind(kind: GraphEdgeKind): boolean {
  return (
    kind !== "shares_topic" &&
    kind !== "uses_mashal" &&
    kind !== "echoes_without_naming" &&
    kind !== "cross_year_evolution" &&
    kind !== "calendar_bridge"
  );
}

/**
 * Compile a raw `data/indexes/graph_topology.json` payload (supporting both
 * object-encoded and compact integer/tuple-encoded schemas) into an indexed
 * in-memory `CompiledGraphIndex` ready for O(degree) traversal queries.
 */
function readStringOrNumberField(
  obj: Readonly<Record<string, unknown>>,
  keys: readonly string[],
  fallback: string,
): string {
  for (const k of keys) {
    const v = obj[k];
    if (typeof v === "string" && v.trim() !== "") return v.trim();
    if (typeof v === "number" && Number.isFinite(v)) return String(v);
  }
  return fallback;
}

export function compileGraphTopology(rawDoc: unknown): CompiledGraphIndex {
  if (!isPlainObj(rawDoc)) {
    return createEmptyGraphIndex();
  }

  const nodeKindTable = Array.isArray(rawDoc["node_kinds"])
    ? (rawDoc["node_kinds"] as readonly unknown[]).map((x) =>
        typeof x === "string" ? x : "",
      )
    : [];
  const edgeKindTable = Array.isArray(rawDoc["edge_kinds"])
    ? (rawDoc["edge_kinds"] as readonly unknown[]).map((x) =>
        typeof x === "string" ? x : "",
      )
    : [];

  const rawNodesField: unknown = rawDoc["nodes"];
  const rawNodes: readonly unknown[] = Array.isArray(rawNodesField) ? rawNodesField : [];
  const nodes: GraphNode[] = [];
  const nodeById = new Map<string, GraphNode>();
  let maamarCount = 0;

  for (let i = 0; i < rawNodes.length; i++) {
    const item: unknown = rawNodes[i];
    if (!isPlainObj(item)) continue;

    const idx = typeof item["idx"] === "number" ? Math.trunc(item["idx"]) : i;
    const rawKindVal = item["kind"] ?? item["node_type"] ?? item["type"];
    const kindStr =
      typeof rawKindVal === "number"
        ? (nodeKindTable[rawKindVal] ?? "CanonicalSource")
        : rawKindVal;
    const kind = coerceNodeKind(kindStr);
    if (kind === "Maamar") maamarCount++;

    const id = readStringOrNumberField(
      item,
      ["node_id", "id", "key"],
      `${kind}:${String(idx)}`,
    );
    const labelHe = readStringOrNumberField(
      item,
      ["label_he", "title_he", "display_he"],
      id,
    );
    const df =
      typeof item["df"] === "number" && Number.isFinite(item["df"]) && item["df"] >= 1
        ? Math.trunc(item["df"])
        : 1;
    const yearRaw = item["year"] ?? item["year_numeric"];
    const year =
      typeof yearRaw === "number" && Number.isFinite(yearRaw) && yearRaw > 0
        ? Math.trunc(yearRaw)
        : undefined;
    const seqRaw = item["sequence_in_year"] ?? item["seq"];
    const sequenceInYear =
      typeof seqRaw === "number" && Number.isFinite(seqRaw) && seqRaw >= 1
        ? Math.trunc(seqRaw)
        : undefined;

    const tierRaw = item["tier"] ?? item["chronology_tier"];
    const category = typeof item["category"] === "string" ? item["category"] : undefined;
    const sefariaRef = typeof item["sefaria_ref"] === "string" ? item["sefaria_ref"] : undefined;
    const tier: ChronologyTier =
      typeof tierRaw === "number" && tierRaw >= 1 && tierRaw <= 7
        ? (Math.trunc(tierRaw) as ChronologyTier)
        : inferChronologyTier(category ?? kind, sefariaRef);

    const stream = typeof item["stream"] === "string" ? item["stream"] : undefined;
    const courtRaw = item["court"] ?? item["court_id"];
    const court = typeof courtRaw === "string" ? courtRaw : undefined;
    const sectionId = typeof item["section_id"] === "string" ? item["section_id"] : undefined;
    const centRaw = item["centrality"] ?? item["bridge_weight"];
    const centrality =
      typeof centRaw === "number" && Number.isFinite(centRaw) ? centRaw : 0;

    const node: GraphNode = {
      idx: nodes.length,
      id,
      kind,
      labelHe,
      df,
      ...(year !== undefined ? { year } : {}),
      ...(sequenceInYear !== undefined ? { sequenceInYear } : {}),
      tier,
      ...(category !== undefined ? { category } : {}),
      ...(stream !== undefined ? { stream } : {}),
      ...(court !== undefined ? { court } : {}),
      ...(sectionId !== undefined ? { sectionId } : {}),
      ...(sefariaRef !== undefined ? { sefariaRef } : {}),
      centrality,
    };

    nodes.push(node);
    nodeById.set(id, node);
    if (kind === "Maamar" && id.startsWith("maamar:")) {
      nodeById.set(id.slice("maamar:".length), node);
    }
    if (sefariaRef !== undefined && sefariaRef !== "" && !nodeById.has(sefariaRef)) {
      nodeById.set(sefariaRef, node);
    }
  }

  const totalMaamarim = Math.max(
    1,
    typeof rawDoc["total_maamarim"] === "number"
      ? Math.trunc(rawDoc["total_maamarim"])
      : maamarCount,
  );

  // Map original `idx` if sparse to contiguous `0..nodes.length-1`
  const origIdxToContig = new Map<number, number>();
  for (let i = 0; i < rawNodes.length; i++) {
    const item: unknown = rawNodes[i];
    const origIdx = isPlainObj(item) && typeof item["idx"] === "number" ? Math.trunc(item["idx"]) : i;
    const mapped = nodes[i];
    if (mapped !== undefined) {
      origIdxToContig.set(origIdx, mapped.idx);
    }
  }

  const outgoing: GraphEdge[][] = Array.from({ length: nodes.length }, () => []);
  const incoming: GraphEdge[][] = Array.from({ length: nodes.length }, () => []);
  const edges: GraphEdge[] = [];

  const rawEdgesField: unknown = rawDoc["edges"];
  const rawEdges: readonly unknown[] = Array.isArray(rawEdgesField) ? rawEdgesField : [];
  for (const re of rawEdges) {
    let rawSrc: unknown;
    let rawTgt: unknown;
    let rawKind: unknown;
    let rawWeight: unknown;
    let segIndex: number | undefined;
    let angleId: string | undefined;
    let angleLabelHe: string | undefined;
    let explicitVerified: boolean | undefined;

    if (Array.isArray(re)) {
      rawSrc = re[0];
      rawTgt = re[1];
      rawKind = typeof re[2] === "number" ? edgeKindTable[re[2]] : re[2];
      rawWeight = re[3];
      if (typeof re[4] === "number" && re[4] >= 1) segIndex = Math.trunc(re[4]);
    } else if (isPlainObj(re)) {
      rawSrc = re["source_idx"] ?? re["src"] ?? re["source"] ?? re["u"];
      rawTgt = re["target_idx"] ?? re["dst"] ?? re["target"] ?? re["v"];
      const rk = re["kind"] ?? re["edge_type"] ?? re["intent"];
      rawKind = typeof rk === "number" ? edgeKindTable[rk] : rk;
      rawWeight = re["weight"] ?? re["idf_weight"];
      if (typeof re["seg_index"] === "number" && re["seg_index"] >= 1) {
        segIndex = Math.trunc(re["seg_index"]);
      }
      if (typeof re["angle_id"] === "string" && re["angle_id"]) angleId = re["angle_id"];
      if (typeof re["angle_label_he"] === "string" && re["angle_label_he"]) {
        angleLabelHe = re["angle_label_he"];
      }
      if (typeof re["verified"] === "boolean") explicitVerified = re["verified"];
    } else {
      continue;
    }

    const srcIdx = resolveEndpointIdx(rawSrc, origIdxToContig, nodeById);
    const tgtIdx = resolveEndpointIdx(rawTgt, origIdxToContig, nodeById);
    if (srcIdx === null || tgtIdx === null || srcIdx === tgtIdx) continue;

    const tgtNode = nodes[tgtIdx];
    if (tgtNode === undefined) continue;

    const kind = coerceEdgeKind(rawKind);
    const weight =
      typeof rawWeight === "number" && Number.isFinite(rawWeight) && rawWeight > 0
        ? rawWeight
        : computeIdfStepCost(tgtNode.df, totalMaamarim);

    const edge: GraphEdge = {
      sourceIdx: srcIdx,
      targetIdx: tgtIdx,
      kind,
      weight,
      ...(segIndex !== undefined ? { segIndex } : {}),
      ...(angleId !== undefined ? { angleId } : {}),
      ...(angleLabelHe !== undefined ? { angleLabelHe } : {}),
      verified: explicitVerified ?? isDeterministicVerifiedEdgeKind(kind),
    };

    edges.push(edge);
    outgoing[srcIdx]?.push(edge);
    incoming[tgtIdx]?.push(edge);
  }

  return {
    totalMaamarim,
    nodes,
    edges,
    nodeById,
    outgoingByIdx: outgoing,
    incomingByIdx: incoming,
  };
}

function resolveEndpointIdx(
  raw: unknown,
  origIdxToContig: ReadonlyMap<number, number>,
  nodeById: ReadonlyMap<string, GraphNode>,
): number | null {
  if (typeof raw === "number" && Number.isInteger(raw)) {
    return origIdxToContig.get(raw) ?? null;
  }
  if (typeof raw === "string") {
    return nodeById.get(raw)?.idx ?? null;
  }
  return null;
}

function createEmptyGraphIndex(): CompiledGraphIndex {
  return {
    totalMaamarim: 1,
    nodes: [],
    edges: [],
    nodeById: new Map(),
    outgoingByIdx: [],
    incomingByIdx: [],
  };
}

/**
 * Build a `CompiledGraphIndex` directly from an in-memory collection of `Maamar`
 * shards (useful for unit tests and single-maamar fallback before `graph_topology.json` resolves).
 */
export function buildGraphIndexFromMaamarim(maamarim: readonly Maamar[]): CompiledGraphIndex {
  const rawNodes: Record<string, unknown>[] = [];
  const nodeIndexByKey = new Map<string, number>();
  const dfMap = new Map<string, Set<string>>();

  const ensureNode = (key: string, props: Record<string, unknown>): number => {
    const existing = nodeIndexByKey.get(key);
    if (existing !== undefined) return existing;
    const idx = rawNodes.length;
    rawNodes.push({ idx, node_id: key, ...props });
    nodeIndexByKey.set(key, idx);
    return idx;
  };

  const bumpDf = (key: string, maamarId: string): void => {
    let s = dfMap.get(key);
    if (s === undefined) {
      s = new Set();
      dfMap.set(key, s);
    }
    s.add(maamarId);
  };

  const rawEdges: Record<string, unknown>[] = [];

  for (const m of maamarim) {
    const mKey = m.maamar_id;
    const mIdx = ensureNode(mKey, {
      kind: "Maamar",
      label_he: m.title.header_he,
      year: m.year.numeric,
      sequence_in_year: m.sequence_in_year,
      tier: 7,
      section_id: m.section_id,
    });
    bumpDf(mKey, m.maamar_id);

    for (const cit of m.citations ?? []) {
      const ref = (cit.sefaria_ref || cit.display_ref_he || cit.citation_id).trim();
      if (!ref) continue;
      const srcKey = `src:${ref}`;
      const sIdx = ensureNode(srcKey, {
        kind: "CanonicalSource",
        label_he: cit.display_ref_he || ref,
        sefaria_ref: cit.sefaria_ref ?? ref,
        category: cit.category,
        tier: inferChronologyTier(cit.category, cit.sefaria_ref),
      });
      bumpDf(srcKey, m.maamar_id);
      rawEdges.push({
        src: mIdx,
        dst: sIdx,
        kind: classifyCitationSciteIntent(cit),
        seg_index: cit.seg_index,
        ...(cit.angle_id ? { angle_id: cit.angle_id } : {}),
        ...(cit.angle_label_he ? { angle_label_he: cit.angle_label_he } : {}),
      });

      if (cit.motif_id) {
        const motifKey = `motif:${cit.motif_id}`;
        const motIdx = ensureNode(motifKey, {
          kind: "Motif",
          label_he: cit.display_ref_he || cit.motif_id,
        });
        bumpDf(motifKey, m.maamar_id);
        rawEdges.push({ src: mIdx, dst: motIdx, kind: "shares_motif", seg_index: cit.seg_index });
      }
    }

    for (const par of m.parallels ?? []) {
      const edgeKind: GraphEdgeKind =
        par.tier === "ayen_od" ? "parallel_ayen_od" : "parallel_iyun";
      if (par.target_maamar_id) {
        const tIdx = ensureNode(par.target_maamar_id, {
          kind: "Maamar",
          label_he: par.display_ref_he || par.target_maamar_id,
          tier: 7,
        });
        bumpDf(par.target_maamar_id, m.maamar_id);
        rawEdges.push({ src: mIdx, dst: tIdx, kind: edgeKind, seg_index: par.seg_index });
      } else {
        const wKey = `work:${par.target_work.sefer_he}`;
        const wIdx = ensureNode(wKey, {
          kind: "Work",
          label_he: par.display_ref_he || par.target_work.sefer_he,
          stream: par.target_work.intellectual_stream,
          court: par.target_work.court_id,
          tier: 6,
        });
        bumpDf(wKey, m.maamar_id);
        rawEdges.push({ src: mIdx, dst: wIdx, kind: edgeKind, seg_index: par.seg_index });
      }
    }

    for (const sr of m.self_refs ?? []) {
      if (!sr.target_maamar_id || sr.target_maamar_id === m.maamar_id) continue;
      const tIdx = ensureNode(sr.target_maamar_id, {
        kind: "Maamar",
        label_he: sr.display_ref_he || sr.target_maamar_id,
        tier: 7,
      });
      bumpDf(sr.target_maamar_id, m.maamar_id);
      rawEdges.push({ src: mIdx, dst: tIdx, kind: "self_ref", seg_index: sr.seg_index });
    }

    for (const tm of m.theme_memberships ?? []) {
      const topKey = `topic:${tm.theme_id}`;
      const topIdx = ensureNode(topKey, {
        kind: "Topic",
        label_he: tm.theme_id,
      });
      bumpDf(topKey, m.maamar_id);
      rawEdges.push({ src: mIdx, dst: topIdx, kind: "shares_topic" });
    }
  }

  for (const rn of rawNodes) {
    const id = typeof rn["node_id"] === "string" ? rn["node_id"] : "";
    rn["df"] = dfMap.get(id)?.size ?? 1;
  }

  return compileGraphTopology({
    total_maamarim: Math.max(1, maamarim.length),
    nodes: rawNodes,
    edges: rawEdges,
  });
}

/* --------------------------------------------------------------------------
   2. Mode 1 — 4-Quadrant Typed Compass Ego-Graph & Incoming Backlinks
   -------------------------------------------------------------------------- */

export type CompassQuadrant = "top" | "right" | "left" | "bottom";

export interface CompassNeighborItem {
  readonly nodeId: string;
  readonly labelHe: string;
  readonly nodeKind: GraphNodeKind;
  readonly quadrant: CompassQuadrant;
  readonly edgeKind: GraphEdgeKind;
  readonly strokeStyle: "solid" | "dashed";
  readonly specificityScore: number;
  readonly tier?: ChronologyTier;
  readonly year?: number;
  readonly sefariaRef?: string;
  readonly segIndex?: number;
}

export interface CompassEgoGraph {
  readonly centerMaamarId: string;
  readonly centerLabelHe: string;
  readonly centerYear?: number;
  /** Top: Classical Tier 1–5 roots (Tanakh, Chazal, Zohar, Rishonim, Maharal). */
  readonly top: readonly CompassNeighborItem[];
  /** Right (RTL earlier): Chassidic lineage predecessors (Tier 6) & earlier-year Shem MiShmuel discourses. */
  readonly right: readonly CompassNeighborItem[];
  /** Left (RTL later): Later-year Shem MiShmuel discourses & Avodah applications. */
  readonly left: readonly CompassNeighborItem[];
  /** Bottom: Shared concepts/topics, kushyos, motifs, meshalim, and halacha bridges. */
  readonly bottom: readonly CompassNeighborItem[];
}

function lookupMaamarNode(index: CompiledGraphIndex, maamarId: string): GraphNode | undefined {
  return index.nodeById.get(maamarId) ?? index.nodeById.get(`maamar:${maamarId}`);
}

function isEarlierMaamar(
  candidate: GraphNode,
  centerYear: number | undefined,
  centerSeq: number | undefined,
  isOutgoingSelfRef: boolean,
): boolean {
  if (candidate.year !== undefined && centerYear !== undefined) {
    if (candidate.year < centerYear) return true;
    if (candidate.year > centerYear) return false;
    if (candidate.sequenceInYear !== undefined && centerSeq !== undefined) {
      return candidate.sequenceInYear < centerSeq;
    }
  }
  return isOutgoingSelfRef;
}

/**
 * Build an anti-hairball 4-Quadrant Typed Compass Ego-Graph around `maamarId`,
 * capping each quadrant to `maxPerQuadrant` (default `8`, `<= 32` total nodes)
 * sorted by IDF specificity (`log(1 + N / df)`).
 */
export function buildCompassEgoGraph(
  index: CompiledGraphIndex,
  maamarId: string,
  options?: {
    readonly maamar?: Maamar | null | undefined;
    readonly maxPerQuadrant?: number | undefined;
  },
): CompassEgoGraph {
  const maxPerQuadrant = Math.max(1, options?.maxPerQuadrant ?? 8);
  const centerNode = lookupMaamarNode(index, maamarId);
  const shard = options?.maamar ?? null;

  const centerYear = centerNode?.year ?? shard?.year.numeric;
  const centerSeq = centerNode?.sequenceInYear ?? shard?.sequence_in_year;
  const centerLabelHe =
    centerNode?.labelHe ?? shard?.title.header_he ?? maamarId;

  const buckets: Record<CompassQuadrant, Map<string, CompassNeighborItem>> = {
    top: new Map(),
    right: new Map(),
    left: new Map(),
    bottom: new Map(),
  };
  const globalByCanonicalKey = new Map<
    string,
    { readonly quadrant: CompassQuadrant; readonly key: string; readonly score: number }
  >();

  const canonicalCompassKey = (item: CompassNeighborItem): string => {
    if (item.nodeKind === "Maamar") {
      const cleanMid = item.nodeId.startsWith("maamar:")
        ? item.nodeId.slice("maamar:".length)
        : item.nodeId;
      return `maamar:${cleanMid.toLowerCase()}`;
    }
    const rawRef = (
      item.sefariaRef ??
      (item.nodeId.startsWith("source:")
        ? item.nodeId.slice("source:".length)
        : item.nodeId.startsWith("src:")
          ? item.nodeId.slice("src:".length)
          : "")
    ).trim();
    if (rawRef !== "") {
      return `source:${rawRef.toLowerCase().replace(/\s+/g, " ")}`;
    }
    return `${item.nodeKind.toLowerCase()}:${item.labelHe.trim() || item.nodeId.toLowerCase()}`;
  };

  const addCandidate = (item: CompassNeighborItem): void => {
    const canonKey = canonicalCompassKey(item);
    const existing = globalByCanonicalKey.get(canonKey);
    if (existing !== undefined) {
      if (item.specificityScore <= existing.score) return;
      buckets[existing.quadrant].delete(existing.key);
    }
    buckets[item.quadrant].set(canonKey, item);
    globalByCanonicalKey.set(canonKey, {
      quadrant: item.quadrant,
      key: canonKey,
      score: item.specificityScore,
    });
  };

  if (centerNode !== undefined) {
    const outEdges = index.outgoingByIdx[centerNode.idx] ?? [];
    for (const e of outEdges) {
      const target = index.nodes[e.targetIdx];
      if (target === undefined || target.id === centerNode.id) continue;
      const quadrant = classifyNeighborQuadrant(target, centerYear, centerSeq, true, e.kind);
      const isTypedPred = (TYPED_SCHOLARLY_PREDICATES as readonly string[]).includes(e.kind);
      const spec =
        Math.log(1 + index.totalMaamarim / Math.max(1, target.df)) +
        (isTypedPred ? 0.72 : e.kind === "cross_year_evolution" || e.kind === "calendar_bridge" ? 0.65 : 0);
      addCandidate({
        nodeId: target.id,
        labelHe: target.labelHe,
        nodeKind: target.kind,
        quadrant,
        edgeKind: e.kind,
        strokeStyle: e.verified ? "solid" : "dashed",
        specificityScore: Number(spec.toFixed(4)),
        ...(target.tier !== undefined ? { tier: target.tier } : {}),
        ...(target.year !== undefined ? { year: target.year } : {}),
        ...(target.sefariaRef !== undefined ? { sefariaRef: target.sefariaRef } : {}),
        ...(e.segIndex !== undefined ? { segIndex: e.segIndex } : {}),
      });
    }

    const inEdges = index.incomingByIdx[centerNode.idx] ?? [];
    for (const e of inEdges) {
      const source = index.nodes[e.sourceIdx];
      if (source === undefined || source.id === centerNode.id) continue;
      const quadrant = classifyNeighborQuadrant(source, centerYear, centerSeq, false, e.kind);
      const isTypedPredIn = (TYPED_SCHOLARLY_PREDICATES as readonly string[]).includes(e.kind);
      const spec =
        Math.log(1 + index.totalMaamarim / Math.max(1, source.df)) +
        (isTypedPredIn ? 0.72 : e.kind === "cross_year_evolution" || e.kind === "calendar_bridge" ? 0.65 : 0);
      addCandidate({
        nodeId: source.id,
        labelHe: source.labelHe,
        nodeKind: source.kind,
        quadrant,
        edgeKind: e.kind,
        strokeStyle: e.verified ? "solid" : "dashed",
        specificityScore: Number(spec.toFixed(4)),
        ...(source.tier !== undefined ? { tier: source.tier } : {}),
        ...(source.year !== undefined ? { year: source.year } : {}),
        ...(source.sefariaRef !== undefined ? { sefariaRef: source.sefariaRef } : {}),
        ...(e.segIndex !== undefined ? { segIndex: e.segIndex } : {}),
      });
    }
  }

  // Augment directly from loaded `Maamar` shard when present (covers mavo halacha bridge / avodah / rich refs)
  if (shard !== null) {
    for (const cit of shard.citations ?? []) {
      const ref = (cit.sefaria_ref || cit.display_ref_he || "").trim();
      if (!ref) continue;
      const tier = inferChronologyTier(cit.category, cit.sefaria_ref);
      const quadrant: CompassQuadrant = tier <= 5 ? "top" : "right";
      addCandidate({
        nodeId: `src:${ref}`,
        labelHe: cit.display_ref_he || ref,
        nodeKind: "CanonicalSource",
        quadrant,
        edgeKind: classifyCitationSciteIntent(cit),
        strokeStyle: isSourceTextUnavailable(cit) ? "dashed" : "solid",
        specificityScore: tier === 5 ? 3.4 : tier >= 3 ? 2.8 : 2.2,
        tier,
        ...(cit.sefaria_ref ? { sefariaRef: cit.sefaria_ref } : {}),
        segIndex: cit.seg_index,
      });
    }

    for (const par of shard.parallels ?? []) {
      const edgeKind: GraphEdgeKind =
        par.tier === "ayen_od" ? "parallel_ayen_od" : "parallel_iyun";
      if (par.target_maamar_id) {
        const targetNode = lookupMaamarNode(index, par.target_maamar_id);
        const earlier =
          targetNode !== undefined
            ? isEarlierMaamar(targetNode, centerYear, centerSeq, false)
            : false;
        addCandidate({
          nodeId: par.target_maamar_id,
          labelHe: par.display_ref_he || par.target_work.sefer_he,
          nodeKind: "Maamar",
          quadrant: earlier ? "right" : "left",
          edgeKind,
          strokeStyle: "solid",
          specificityScore: 3.1,
          tier: 7,
          ...(targetNode?.year !== undefined ? { year: targetNode.year } : {}),
          segIndex: par.seg_index,
        });
      } else {
        addCandidate({
          nodeId: `work:${par.target_work.sefer_he}`,
          labelHe: par.display_ref_he || par.target_work.sefer_he,
          nodeKind: "Work",
          quadrant: "right",
          edgeKind,
          strokeStyle: par.target_work.reliability === "oral_tradition" ? "dashed" : "solid",
          specificityScore: 3.3,
          tier: 6,
          segIndex: par.seg_index,
        });
      }
    }

    for (const sr of shard.self_refs ?? []) {
      if (!sr.target_maamar_id || sr.target_maamar_id === shard.maamar_id) continue;
      addCandidate({
        nodeId: sr.target_maamar_id,
        labelHe: sr.display_ref_he || sr.target_maamar_id,
        nodeKind: "Maamar",
        quadrant: "right",
        edgeKind: "self_ref",
        strokeStyle: "solid",
        specificityScore: 3.8,
        tier: 7,
        segIndex: sr.seg_index,
      });
    }

    const hb = shard.mavo?.core_yesod?.halacha_to_chassidus_bridge;
    if (hb?.halachic_topic_he) {
      addCandidate({
        nodeId: `halacha:${shard.maamar_id}`,
        labelHe: hb.halachic_topic_he,
        nodeKind: "HalachaBridge",
        quadrant: "bottom",
        edgeKind: "halacha_bridge",
        strokeStyle: "solid",
        specificityScore: 3.5,
      });
    }
  }

  const finalize = (q: CompassQuadrant): readonly CompassNeighborItem[] =>
    [...buckets[q].values()]
      .sort((a, b) => {
        const diff = b.specificityScore - a.specificityScore;
        return diff !== 0 ? diff : a.labelHe.localeCompare(b.labelHe, "he");
      })
      .slice(0, maxPerQuadrant);

  return {
    centerMaamarId: maamarId,
    centerLabelHe,
    ...(centerYear !== undefined ? { centerYear } : {}),
    top: finalize("top"),
    right: finalize("right"),
    left: finalize("left"),
    bottom: finalize("bottom"),
  };
}

function classifyNeighborQuadrant(
  node: GraphNode,
  centerYear: number | undefined,
  centerSeq: number | undefined,
  isOutgoingFromCenter: boolean,
  edgeKind?: GraphEdgeKind,
): CompassQuadrant {
  if (
    node.kind === "Topic" ||
    node.kind === "Kushya" ||
    node.kind === "Motif" ||
    node.kind === "Mashal" ||
    node.kind === "InterpretiveAngle" ||
    node.kind === "HalachaBridge"
  ) {
    return "bottom";
  }
  if (node.kind === "Maamar") {
    if (
      edgeKind === "contrasts_with" ||
      ((edgeKind === "calendar_bridge" || edgeKind === "co_develops") &&
        (node.year === undefined || centerYear === undefined || node.year === centerYear))
    ) {
      return "bottom";
    }
    const forwardEvolution =
      edgeKind === "cross_year_evolution" || edgeKind === "evolves_into";
    return isEarlierMaamar(
      node,
      centerYear,
      centerSeq,
      forwardEvolution ? !isOutgoingFromCenter : isOutgoingFromCenter,
    )
      ? "right"
      : "left";
  }
  if (node.kind === "ChassidicCourt" || node.tier === 6) {
    return "right";
  }
  if (node.kind === "Work" || node.kind === "Author") {
    if (
      (node.tier !== undefined && node.tier <= 5) ||
      (node.year !== undefined && node.year > 0 && node.year < 1700)
    ) {
      return "top";
    }
    return "right";
  }
  return "top";
}

export interface IncomingBacklinkItem {
  readonly sourceMaamarId: string;
  readonly labelHe: string;
  readonly year?: number;
  readonly edgeKind: GraphEdgeKind;
  readonly segIndex?: number;
}

/** Return incoming discourse backlinks (`self_ref` / `parallel`) for the end-of-maamar "Just Keep Reading" footer. */
export function getMaamarIncomingBacklinks(
  index: CompiledGraphIndex,
  maamarId: string,
): readonly IncomingBacklinkItem[] {
  const center = lookupMaamarNode(index, maamarId);
  if (center === undefined) return [];
  const seen = new Set<string>();
  const out: IncomingBacklinkItem[] = [];

  for (const edge of index.incomingByIdx[center.idx] ?? []) {
    const src = index.nodes[edge.sourceIdx];
    if (src?.kind !== "Maamar" || src.id === center.id) continue;
    const cleanId = src.id.startsWith("maamar:") ? src.id.slice("maamar:".length) : src.id;
    if (seen.has(cleanId)) continue;
    seen.add(cleanId);
    out.push({
      sourceMaamarId: cleanId,
      labelHe: src.labelHe,
      ...(src.year !== undefined ? { year: src.year } : {}),
      edgeKind: edge.kind,
      ...(edge.segIndex !== undefined ? { segIndex: edge.segIndex } : {}),
    });
  }

  out.sort((a, b) => {
    const yd = (a.year ?? 9999) - (b.year ?? 9999);
    return yd !== 0 ? yd : a.sourceMaamarId.localeCompare(b.sourceMaamarId);
  });
  return out;
}

/* --------------------------------------------------------------------------
   3. Mode 4 — IDF-Penalized Shortest-Path Bridge (Top k=3 2-to-4-Hop Paths)
   -------------------------------------------------------------------------- */

export interface IdfPathStep {
  readonly fromNodeId: string;
  readonly toNodeId: string;
  readonly edgeKind: GraphEdgeKind;
  readonly traversedDirection: "forward" | "reverse";
  readonly stepCost: number;
  readonly verified: boolean;
}

export interface IdfShortestPath {
  readonly nodes: readonly GraphNode[];
  readonly steps: readonly IdfPathStep[];
  readonly hopCount: number;
  readonly totalCost: number;
}

export interface FindIdfShortestPathsOptions {
  readonly k?: number | undefined;
  readonly minHops?: number | undefined;
  readonly maxHops?: number | undefined;
  /** Encourage distinct intermediate bridge nodes across the top-k results (default `true`). */
  readonly diversifyIntermediates?: boolean | undefined;
}

interface UndirectedNeighbor {
  readonly neighborIdx: number;
  readonly edgeKind: GraphEdgeKind;
  readonly direction: "forward" | "reverse";
  readonly edgeWeight: number;
  readonly verified: boolean;
}

interface PathSearchState {
  readonly currentIdx: number;
  readonly pathIdxs: readonly number[];
  readonly steps: readonly IdfPathStep[];
  readonly cost: number;
}

/**
 * Find the top `k` (default `3`) loopless `2..4`-hop bridge paths between
 * `sourceNodeId` and `targetNodeId`, penalizing high-DF hub nodes via
 * `1 / log(1 + N / df)` so routes favor specific Torah/Chassidic bridges.
 */
export function findIdfShortestPaths(
  index: CompiledGraphIndex,
  sourceNodeId: string,
  targetNodeId: string,
  options?: FindIdfShortestPathsOptions,
): readonly IdfShortestPath[] {
  const startNode = lookupMaamarNode(index, sourceNodeId) ?? index.nodeById.get(sourceNodeId);
  const goalNode = lookupMaamarNode(index, targetNodeId) ?? index.nodeById.get(targetNodeId);
  if (startNode === undefined || goalNode === undefined || startNode.idx === goalNode.idx) {
    return [];
  }

  const k = Math.max(1, options?.k ?? 3);
  const minHops = Math.max(1, options?.minHops ?? 2);
  const maxHops = Math.max(minHops, Math.min(6, options?.maxHops ?? 4));
  const diversify = options?.diversifyIntermediates !== false;

  const getNeighbors = (uIdx: number): readonly UndirectedNeighbor[] => {
    const bestByNeighbor = new Map<number, UndirectedNeighbor>();
    for (const e of index.outgoingByIdx[uIdx] ?? []) {
      const prev = bestByNeighbor.get(e.targetIdx);
      if (prev === undefined || e.weight < prev.edgeWeight) {
        bestByNeighbor.set(e.targetIdx, {
          neighborIdx: e.targetIdx,
          edgeKind: e.kind,
          direction: "forward",
          edgeWeight: e.weight,
          verified: e.verified,
        });
      }
    }
    for (const e of index.incomingByIdx[uIdx] ?? []) {
      const prev = bestByNeighbor.get(e.sourceIdx);
      if (prev === undefined || e.weight < prev.edgeWeight) {
        bestByNeighbor.set(e.sourceIdx, {
          neighborIdx: e.sourceIdx,
          edgeKind: e.kind,
          direction: "reverse",
          edgeWeight: e.weight,
          verified: e.verified,
        });
      }
    }
    return [...bestByNeighbor.values()];
  };

  // Binary min-heap priority queue ordered by `state.cost`
  const heap: PathSearchState[] = [
    {
      currentIdx: startNode.idx,
      pathIdxs: [startNode.idx],
      steps: [],
      cost: 0,
    },
  ];

  const pushHeap = (st: PathSearchState): void => {
    heap.push(st);
    let i = heap.length - 1;
    while (i > 0) {
      const parent = (i - 1) >> 1;
      const pItem = heap[parent];
      if (pItem === undefined || pItem.cost <= st.cost) break;
      heap[i] = pItem;
      i = parent;
    }
    heap[i] = st;
  };

  const popHeap = (): PathSearchState | undefined => {
    if (heap.length === 0) return undefined;
    const top = heap[0];
    const last = heap.pop();
    if (heap.length > 0 && last !== undefined) {
      let i = 0;
      const len = heap.length;
      while (i * 2 + 1 < len) {
        const left = i * 2 + 1;
        const right = left + 1;
        let smallest = i;
        let smallestCost = last.cost;
        const lItem = heap[left];
        if (lItem !== undefined && lItem.cost < smallestCost) {
          smallest = left;
          smallestCost = lItem.cost;
        }
        const rItem = right < len ? heap[right] : undefined;
        if (rItem !== undefined && rItem.cost < smallestCost) {
          smallest = right;
        }
        if (smallest === i) break;
        const chosenChild = heap[smallest];
        if (chosenChild === undefined) break;
        heap[i] = chosenChild;
        i = smallest;
      }
      heap[i] = last;
    }
    return top;
  };

  // Dominance cap per `(nodeIdx, hopCount)` keeps search fast on 20k+ node topologies
  const expansionsPerNodeHop = new Map<number, number>();
  const maxPerNodeHop = Math.max(12, k * 6);
  const candidatePoolLimit = k * 8;
  const completed: IdfShortestPath[] = [];
  const seenSignatures = new Set<string>();

  while (heap.length > 0 && completed.length < candidatePoolLimit) {
    const cur = popHeap();
    if (cur === undefined) break;
    const hops = cur.steps.length;

    if (cur.currentIdx === goalNode.idx) {
      if (hops >= minHops && hops <= maxHops) {
        const sig = cur.pathIdxs.join("->");
        if (!seenSignatures.has(sig)) {
          seenSignatures.add(sig);
          const resolvedNodes: GraphNode[] = [];
          for (const ni of cur.pathIdxs) {
            const gn = index.nodes[ni];
            if (gn !== undefined) resolvedNodes.push(gn);
          }
          completed.push({
            nodes: resolvedNodes,
            steps: cur.steps,
            hopCount: hops,
            totalCost: Number(cur.cost.toFixed(6)),
          });
        }
      }
      continue;
    }

    if (hops >= maxHops) continue;

    const nhKey = cur.currentIdx * 16 + hops;
    const visitedCount = expansionsPerNodeHop.get(nhKey) ?? 0;
    if (visitedCount >= maxPerNodeHop) continue;
    expansionsPerNodeHop.set(nhKey, visitedCount + 1);

    const uNode = index.nodes[cur.currentIdx];
    if (uNode === undefined) continue;

    for (const nb of getNeighbors(cur.currentIdx)) {
      if (cur.pathIdxs.includes(nb.neighborIdx)) continue; // strictly loopless
      const nextHops = hops + 1;
      if (nb.neighborIdx === goalNode.idx && nextHops < minHops) continue;
      if (nb.neighborIdx !== goalNode.idx && nextHops >= maxHops) continue;

      const vNode = index.nodes[nb.neighborIdx];
      if (vNode === undefined) continue;

      // Intermediate hub penalty `1 / log(1 + N / df)` dominates route choice
      const intermediateHubCost =
        nb.neighborIdx === goalNode.idx
          ? 0.05
          : computeIdfStepCost(vNode.df, index.totalMaamarim);
      const unverifiedPenalty = nb.verified ? 0 : 0.12;
      const stepCost = Number((intermediateHubCost + unverifiedPenalty).toFixed(6));

      pushHeap({
        currentIdx: nb.neighborIdx,
        pathIdxs: [...cur.pathIdxs, nb.neighborIdx],
        steps: [
          ...cur.steps,
          {
            fromNodeId: uNode.id,
            toNodeId: vNode.id,
            edgeKind: nb.edgeKind,
            traversedDirection: nb.direction,
            stepCost,
            verified: nb.verified,
          },
        ],
        cost: cur.cost + stepCost,
      });
    }
  }

  const comparePaths = (a: IdfShortestPath, b: IdfShortestPath): number => {
    const cd = a.totalCost - b.totalCost;
    return cd !== 0 ? cd : a.hopCount - b.hopCount;
  };

  completed.sort(comparePaths);
  if (!diversify || completed.length <= k) {
    return completed.slice(0, k);
  }

  // Greedy Yen diversity pass: prefer paths with distinct intermediate bridge sets first
  const chosen: IdfShortestPath[] = [];
  const usedIntermediates = new Set<number>();
  const deferred: IdfShortestPath[] = [];

  for (const cand of completed) {
    if (chosen.length >= k) break;
    const intermediates = cand.nodes.slice(1, -1).map((n) => n.idx);
    const overlapsAll =
      intermediates.length > 0 && intermediates.every((idx) => usedIntermediates.has(idx));
    if (!overlapsAll) {
      chosen.push(cand);
      for (const idx of intermediates) usedIntermediates.add(idx);
    } else {
      deferred.push(cand);
    }
  }

  for (const d of deferred) {
    if (chosen.length >= k) break;
    chosen.push(d);
  }

  chosen.sort(comparePaths);
  return chosen;
}

/* --------------------------------------------------------------------------
   4. Mode 3 — Scite-Style Source Reverse-Explorer
   -------------------------------------------------------------------------- */

export interface SciteAppearanceItem {
  readonly maamarId: string;
  readonly maamarTitleHe: string;
  readonly segIndex: number;
  readonly year?: number;
  readonly yearHe?: string;
  readonly sectionId?: string;
  readonly citationId?: string;
  readonly intent: SciteCitationIntent;
  readonly angleId: string;
  readonly angleLabelHe: string;
}

export interface SciteAngleCluster {
  readonly angleId: string;
  readonly angleLabelHe: string;
  readonly appearances: readonly SciteAppearanceItem[];
}

export interface SourceReverseExplorerResult {
  readonly sefariaRef: string;
  readonly displayRefHe: string;
  readonly totalAppearances: number;
  readonly intentTallies: Readonly<Record<SciteCitationIntent, number>>;
  readonly angleClusters: readonly SciteAngleCluster[];
}

const SCITE_INTENT_DEFAULT_ANGLE_LABELS_HE: Readonly<Record<SciteCitationIntent, string>> = {
  quotes_verbatim_corroboration: "הבאת לשון המקור כסיוע",
  extracts_verbal_diyuk: "דיוק בלשון המקור",
  targets_with_kushya: "מוקד קושיא ותמיהה",
  resolves_contradiction_with: "יישוב סתירה והתאמה",
  echoes_without_naming: "הרמזה סמויה בלשון",
  transmits_via_intermediary: "מסירה דרך מקור מתווך",
  qualifies_scope: "סייג וגדר בהבנת המקור",
  reinterprets_baal_drush: "הארה חסידית ודרוש מחודש",
  reinterprets_or_supports: "דרוש והארה מחודשת",
};

function createZeroIntentTallies(): Record<SciteCitationIntent, number> {
  return {
    quotes_verbatim_corroboration: 0,
    extracts_verbal_diyuk: 0,
    targets_with_kushya: 0,
    resolves_contradiction_with: 0,
    echoes_without_naming: 0,
    transmits_via_intermediary: 0,
    qualifies_scope: 0,
    reinterprets_baal_drush: 0,
    reinterprets_or_supports: 0,
  };
}

/**
 * Build a Scite-style reverse citation explorer for a canonical source ref,
 * tallying rhetorical citation intents and clustering discourses by `angle_id`.
 */
export function buildSourceReverseExplorer(
  sefariaRef: string,
  inputs: {
    readonly index?: CompiledGraphIndex | null | undefined;
    readonly maamarim?: readonly Maamar[] | undefined;
    readonly locus?: SourceLocus | null | undefined;
  },
): SourceReverseExplorerResult {
  const targetRef = sefariaRef.trim();
  const tallies = createZeroIntentTallies();
  const appearances: SciteAppearanceItem[] = [];
  const seenKeys = new Set<string>();
  let displayRefHe = inputs.locus?.display_ref_he ?? targetRef;

  // 1. Rich shard citations when loaded
  for (const m of inputs.maamarim ?? []) {
    for (const cit of m.citations ?? []) {
      if ((cit.sefaria_ref || "").trim() !== targetRef) continue;
      if (cit.display_ref_he && displayRefHe === targetRef) {
        displayRefHe = cit.display_ref_he;
      }
      const key = `${m.maamar_id}:${String(cit.seg_index)}:${cit.citation_id}`;
      if (seenKeys.has(key)) continue;
      seenKeys.add(key);

      const intent = classifyCitationSciteIntent(cit);
      tallies[intent]++;
      const angleId = (cit.angle_id || "").trim() || `intent:${intent}`;
      const angleLabelHe =
        (cit.angle_label_he || "").trim() || SCITE_INTENT_DEFAULT_ANGLE_LABELS_HE[intent];

      appearances.push({
        maamarId: m.maamar_id,
        maamarTitleHe: m.title.header_he,
        segIndex: cit.seg_index,
        year: m.year.numeric,
        yearHe: m.year.hebrew,
        sectionId: m.section_id,
        citationId: cit.citation_id,
        intent,
        angleId,
        angleLabelHe,
      });
    }
  }

  // 2. Topology incoming edges onto the CanonicalSource node
  if (inputs.index !== null && inputs.index !== undefined) {
    const srcNode =
      inputs.index.nodeById.get(targetRef) ??
      inputs.index.nodeById.get(`src:${targetRef}`);
    if (srcNode !== undefined) {
      if (displayRefHe === targetRef && srcNode.labelHe) {
        displayRefHe = srcNode.labelHe;
      }
      for (const edge of inputs.index.incomingByIdx[srcNode.idx] ?? []) {
        const mNode = inputs.index.nodes[edge.sourceIdx];
        if (mNode?.kind !== "Maamar") continue;
        const cleanMaamarId = mNode.id.startsWith("maamar:")
          ? mNode.id.slice("maamar:".length)
          : mNode.id;
        const segIdx = edge.segIndex ?? 1;
        const dup = appearances.some(
          (a) => a.maamarId === cleanMaamarId && a.segIndex === segIdx,
        );
        if (dup) continue;

        const intent: SciteCitationIntent = isSciteIntent(edge.kind)
          ? edge.kind
          : "reinterprets_or_supports";
        tallies[intent]++;
        const angleId = edge.angleId ?? `intent:${intent}`;
        const angleLabelHe =
          edge.angleLabelHe ?? SCITE_INTENT_DEFAULT_ANGLE_LABELS_HE[intent];

        appearances.push({
          maamarId: cleanMaamarId,
          maamarTitleHe: mNode.labelHe,
          segIndex: segIdx,
          ...(mNode.year !== undefined ? { year: mNode.year } : {}),
          ...(mNode.sectionId !== undefined ? { sectionId: mNode.sectionId } : {}),
          intent,
          angleId,
          angleLabelHe,
        });
      }
    }
  }

  // 3. Sharded `SourceLocus` appearances fallback
  if (inputs.locus !== null && inputs.locus !== undefined) {
    for (const app of inputs.locus.appearances) {
      const dup = appearances.some(
        (a) => a.maamarId === app.maamar_id && a.segIndex === app.seg_index,
      );
      if (dup) continue;
      const intent = mapRoleToSciteIntent(app.role_in_maamar);
      tallies[intent]++;
      const angleId = (app.angle_id || "").trim() || `intent:${intent}`;
      const angleLabelHe =
        (app.angle_label_he || "").trim() || SCITE_INTENT_DEFAULT_ANGLE_LABELS_HE[intent];

      appearances.push({
        maamarId: app.maamar_id,
        maamarTitleHe: app.maamar_header_he ?? app.maamar_id,
        segIndex: app.seg_index,
        ...(app.year_he !== undefined ? { yearHe: app.year_he } : {}),
        citationId: app.ref_id,
        intent,
        angleId,
        angleLabelHe,
      });
    }
  }

  const clusterMap = new Map<string, { labelHe: string; items: SciteAppearanceItem[] }>();
  for (const app of appearances) {
    let bucket = clusterMap.get(app.angleId);
    if (bucket === undefined) {
      bucket = { labelHe: app.angleLabelHe, items: [] };
      clusterMap.set(app.angleId, bucket);
    }
    bucket.items.push(app);
  }

  const angleClusters: SciteAngleCluster[] = [...clusterMap.entries()]
    .map(([angleId, { labelHe, items }]) => ({
      angleId,
      angleLabelHe: labelHe,
      appearances: [...items].sort((a, b) => {
        const yd = (a.year ?? 9999) - (b.year ?? 9999);
        if (yd !== 0) return yd;
        const md = a.maamarId.localeCompare(b.maamarId);
        return md !== 0 ? md : a.segIndex - b.segIndex;
      }),
    }))
    .sort((a, b) => {
      const ld = b.appearances.length - a.appearances.length;
      return ld !== 0 ? ld : a.angleId.localeCompare(b.angleId);
    });

  return {
    sefariaRef: targetRef,
    displayRefHe,
    totalAppearances: appearances.length,
    intentTallies: tallies,
    angleClusters,
  };
}

function isSciteIntent(kind: GraphEdgeKind): kind is SciteCitationIntent {
  return (ALL_SCITE_INTENTS as readonly string[]).includes(kind);
}

function mapRoleToSciteIntent(role: string | undefined): SciteCitationIntent {
  if (role === "kushya_target") return "targets_with_kushya";
  if (role === "resolved_contradiction") return "resolves_contradiction_with";
  if (role === "diyuk_wording") return "extracts_verbal_diyuk";
  if (role === "qualifies_scope") return "qualifies_scope";
  if (role === "reinterprets_baal_drush") return "reinterprets_baal_drush";
  return "reinterprets_or_supports";
}

/* --------------------------------------------------------------------------
   5. Mode 7 — Multi-Hop Citation Genealogy & Ghost-Source Tree (Tier 1..7)
   -------------------------------------------------------------------------- */

export type GenealogyGhostReason =
  | "cited_via_unavailable"
  | "unresolved_source"
  | "witness_reconstructed_primary";

export interface GenealogyNode {
  readonly id: string;
  readonly tier: ChronologyTier;
  readonly tierLabelHe: string;
  readonly labelHe: string;
  readonly sefariaRef?: string;
  readonly citationId?: string;
  readonly isGhost: boolean;
  readonly ghostReason?: GenealogyGhostReason;
  readonly relationshipNoteHe?: string;
}

export interface GenealogyEdge {
  readonly fromId: string;
  readonly toId: string;
  readonly style: "solid" | "dotted";
  readonly relationLabelHe?: string;
}

export interface GenealogyTreeNode {
  readonly node: GenealogyNode;
  readonly edgeStyleFromParent: "solid" | "dotted";
  readonly children: readonly GenealogyTreeNode[];
}

export interface CitationGenealogyGraph {
  readonly nodes: readonly GenealogyNode[];
  readonly edges: readonly GenealogyEdge[];
  readonly tiers: readonly {
    readonly tier: ChronologyTier;
    readonly labelHe: string;
    readonly nodes: readonly GenealogyNode[];
  }[];
  readonly roots: readonly GenealogyTreeNode[];
}

/**
 * Construct a Tier `1..7` Multi-Hop Citation Genealogy Tree for a `Maamar`
 * (or subset of citations), preserving unavailable intermediaries as dotted
 * ghost nodes (`cited_via`, `quoted_in_witnesses`, `unresolved_source_id`).
 */
export function buildCitationGenealogyTree(
  maamar: Maamar,
  options?: { readonly focusCitationId?: string | undefined },
): CitationGenealogyGraph {
  const allCits = maamar.citations ?? [];
  const citById = new Map<string, Citation>();
  for (const c of allCits) {
    citById.set(c.citation_id, c);
  }

  const targetCits =
    options?.focusCitationId !== undefined && options.focusCitationId !== ""
      ? allCits.filter((c) => c.citation_id === options.focusCitationId)
      : allCits;

  const nodeMap = new Map<string, GenealogyNode>();
  const edgeMap = new Map<string, GenealogyEdge>();

  const upsertNode = (node: GenealogyNode): string => {
    const existing = nodeMap.get(node.id);
    if (existing === undefined || (existing.isGhost && !node.isGhost)) {
      nodeMap.set(node.id, node);
    }
    return node.id;
  };

  const addEdge = (fromId: string, toId: string, style: "solid" | "dotted", relationLabelHe?: string): void => {
    if (fromId === toId) return;
    const key = `${fromId}=>${toId}`;
    const prev = edgeMap.get(key);
    if (prev === undefined || (prev.style === "dotted" && style === "solid")) {
      edgeMap.set(key, {
        fromId,
        toId,
        style,
        ...(relationLabelHe !== undefined ? { relationLabelHe } : {}),
      });
    }
  };

  const smNodeId = `sm:${maamar.maamar_id}`;
  upsertNode({
    id: smNodeId,
    tier: 7,
    tierLabelHe: CHRONOLOGY_TIER_LABELS[7].labelHe,
    labelHe: maamar.title.header_he,
    isGhost: false,
  });

  const makeChainNodeId = (cn: CitationChainNode): string => {
    if (cn.citation_id) {
      const linked = citById.get(cn.citation_id);
      if (linked !== undefined) {
        const ref = (linked.sefaria_ref || linked.display_ref_he || linked.citation_id).trim();
        return `citnode:${ref}`;
      }
      return `chain:${cn.citation_id}`;
    }
    const ref = (cn.sefaria_ref || cn.display_he || "intermediary").trim();
    return `citnode:${ref}`;
  };

  for (const cit of targetCits) {
    const baseRef = (cit.sefaria_ref || cit.display_ref_he || cit.citation_id).trim();
    const primaryId = `citnode:${baseRef}`;
    const primaryTier = inferChronologyTier(cit.category, cit.sefaria_ref);
    const unavailable = isSourceTextUnavailable(cit);
    const hasUnresolved = Boolean(cit.unresolved_source_id);
    const hasQuotedWitnesses = (cit.quoted_in_witnesses?.length ?? 0) > 0;

    const isPrimaryGhost = unavailable || hasUnresolved;
    const ghostReason: GenealogyGhostReason | undefined = hasUnresolved
      ? "unresolved_source"
      : isPrimaryGhost && hasQuotedWitnesses
        ? "witness_reconstructed_primary"
        : isPrimaryGhost
          ? "cited_via_unavailable"
          : undefined;

    upsertNode({
      id: primaryId,
      tier: primaryTier,
      tierLabelHe: CHRONOLOGY_TIER_LABELS[primaryTier].labelHe,
      labelHe: cit.display_ref_he || baseRef,
      ...(cit.sefaria_ref ? { sefariaRef: cit.sefaria_ref } : {}),
      citationId: cit.citation_id,
      isGhost: isPrimaryGhost,
      ...(ghostReason !== undefined ? { ghostReason } : {}),
    });

    // Inner embedded sources (`chain_children`) feed INTO `primaryId`
    for (const child of cit.chain_children ?? []) {
      const linkedChild = child.citation_id ? citById.get(child.citation_id) : undefined;
      const childId = makeChainNodeId(child);
      const childRef = child.sefaria_ref ?? linkedChild?.sefaria_ref;
      const rawChildTier = inferChronologyTier(linkedChild?.category, childRef);
      const minTier = Math.min(primaryTier, rawChildTier);
      const childTier = (minTier >= 1 ? minTier : 1) as ChronologyTier;
      const childGhost =
        child.source_text_available === false ||
        (linkedChild !== undefined && isSourceTextUnavailable(linkedChild));

      upsertNode({
        id: childId,
        tier: childTier,
        tierLabelHe: CHRONOLOGY_TIER_LABELS[childTier].labelHe,
        labelHe: child.display_he ?? linkedChild?.display_ref_he ?? childRef ?? childId,
        ...(childRef ? { sefariaRef: childRef } : {}),
        ...(child.citation_id ? { citationId: child.citation_id } : {}),
        isGhost: childGhost,
        ...(childGhost ? { ghostReason: "cited_via_unavailable" } : {}),
      });
      addEdge(childId, primaryId, childGhost || isPrimaryGhost ? "dotted" : "solid");
    }

    // Intermediaries (`cited_via` or `quoted_in_witnesses`) sit BETWEEN `primaryId` and `smNodeId`
    let connectedViaIntermediary = false;

    if ((cit.cited_via?.length ?? 0) > 0) {
      let prevId = primaryId;
      let prevGhost = isPrimaryGhost;
      let prevTier = primaryTier;

      for (const via of cit.cited_via ?? []) {
        const linkedVia = via.citation_id ? citById.get(via.citation_id) : undefined;
        const viaId = makeChainNodeId(via);
        const viaRef = via.sefaria_ref ?? linkedVia?.sefaria_ref;
        const inferredViaTier = inferChronologyTier(linkedVia?.category, viaRef);
        const clampedTier = Math.min(
          6,
          Math.max(prevTier, inferredViaTier === prevTier && prevTier < 6 ? prevTier + 1 : inferredViaTier),
        ) as ChronologyTier;
        const viaGhost =
          via.source_text_available === false ||
          via.source_provider === "unavailable" ||
          (linkedVia !== undefined && isSourceTextUnavailable(linkedVia));

        upsertNode({
          id: viaId,
          tier: clampedTier,
          tierLabelHe: CHRONOLOGY_TIER_LABELS[clampedTier].labelHe,
          labelHe: via.display_he ?? linkedVia?.display_ref_he ?? viaRef ?? viaId,
          ...(viaRef ? { sefariaRef: viaRef } : {}),
          ...(via.citation_id ? { citationId: via.citation_id } : {}),
          isGhost: viaGhost,
          ...(viaGhost ? { ghostReason: "cited_via_unavailable" } : {}),
        });
        addEdge(prevId, viaId, prevGhost || viaGhost ? "dotted" : "solid", "הובא ב־");
        prevId = viaId;
        prevGhost = viaGhost;
        prevTier = clampedTier;
        connectedViaIntermediary = true;
      }
      addEdge(prevId, smNodeId, prevGhost ? "dotted" : "solid");
    }

    if (hasQuotedWitnesses) {
      for (const qw of cit.quoted_in_witnesses ?? []) {
        const witId = `witness:${qw.sefaria_ref}`;
        const rawWitTier = inferChronologyTier(undefined, qw.sefaria_ref);
        const witTier = Math.min(6, Math.max(primaryTier, rawWitTier, 4)) as ChronologyTier;
        const witGhost = !qw.source_text_available;

        upsertNode({
          id: witId,
          tier: witTier,
          tierLabelHe: CHRONOLOGY_TIER_LABELS[witTier].labelHe,
          labelHe: qw.display_he,
          sefariaRef: qw.sefaria_ref,
          isGhost: witGhost,
          ...(witGhost ? { ghostReason: "cited_via_unavailable" } : {}),
          relationshipNoteHe: qw.relationship_note_he,
        });
        addEdge(primaryId, witId, isPrimaryGhost || witGhost ? "dotted" : "solid", "מובא ב־");
        addEdge(witId, smNodeId, witGhost ? "dotted" : "solid");
        connectedViaIntermediary = true;
      }
    }

    if (!connectedViaIntermediary) {
      addEdge(primaryId, smNodeId, isPrimaryGhost ? "dotted" : "solid");
    }
  }

  // Also include Tier 6 lineage parallels when building full-maamar genealogy
  if (options?.focusCitationId === undefined) {
    for (const par of (maamar.parallels ?? []).filter((p) => p.tier !== "ayen_od")) {
      if (par.target_maamar_id) continue;
      const wId = `parwork:${par.parallel_id}`;
      const isOral = par.target_work.reliability === "oral_tradition";
      upsertNode({
        id: wId,
        tier: 6,
        tierLabelHe: CHRONOLOGY_TIER_LABELS[6].labelHe,
        labelHe: par.display_ref_he || par.target_work.sefer_he,
        ...(par.sefaria_ref ? { sefariaRef: par.sefaria_ref } : {}),
        isGhost: isOral,
      });
      addEdge(wId, smNodeId, isOral ? "dotted" : "solid");
    }
  }

  const nodes = [...nodeMap.values()].sort((a, b) => {
    const td = a.tier - b.tier;
    return td !== 0 ? td : a.labelHe.localeCompare(b.labelHe, "he");
  });
  const edges = [...edgeMap.values()];

  const tierLevels: readonly ChronologyTier[] = [1, 2, 3, 4, 5, 6, 7];
  const tiers = tierLevels
    .map((t) => ({
      tier: t,
      labelHe: CHRONOLOGY_TIER_LABELS[t].labelHe,
      nodes: nodes.filter((n) => n.tier === t),
    }))
    .filter((b) => b.nodes.length > 0);

  // Build cycle-safe tree representation from roots (in-degree 0) down toward Tier 7
  const childrenByParent = new Map<string, GenealogyEdge[]>();
  const inDegree = new Map<string, number>();
  for (const n of nodes) inDegree.set(n.id, 0);
  for (const e of edges) {
    let arr = childrenByParent.get(e.fromId);
    if (arr === undefined) {
      arr = [];
      childrenByParent.set(e.fromId, arr);
    }
    arr.push(e);
    inDegree.set(e.toId, (inDegree.get(e.toId) ?? 0) + 1);
  }

  const buildSubtree = (
    nodeId: string,
    edgeStyleFromParent: "solid" | "dotted",
    ancestors: ReadonlySet<string>,
  ): GenealogyTreeNode | null => {
    const node = nodeMap.get(nodeId);
    if (node === undefined) return null;
    const nextAnc = new Set(ancestors);
    nextAnc.add(nodeId);
    const outEdges = childrenByParent.get(nodeId) ?? [];
    const childTrees: GenealogyTreeNode[] = [];
    for (const oe of outEdges) {
      if (nextAnc.has(oe.toId)) continue;
      const sub = buildSubtree(oe.toId, oe.style, nextAnc);
      if (sub !== null) childTrees.push(sub);
    }
    return {
      node,
      edgeStyleFromParent,
      children: childTrees,
    };
  };

  const rootNodes = nodes.filter((n) => (inDegree.get(n.id) ?? 0) === 0);
  const roots: GenealogyTreeNode[] = [];
  for (const rn of rootNodes.length > 0 ? rootNodes : nodes.slice(0, 1)) {
    const tree = buildSubtree(rn.id, "solid", new Set());
    if (tree !== null) roots.push(tree);
  }

  return {
    nodes,
    edges,
    tiers,
    roots,
  };
}

/* --------------------------------------------------------------------------
   6. Mode 5 — Intra-Maamar Argument Blueprint DAG (Shakla v'Tarya)
   -------------------------------------------------------------------------- */

export type ArgumentBlueprintStage =
  | "opening"
  | "kushya"
  | "mashal_makor"
  | "yesod"
  | "tirutz"
  | "avodah";

export interface ArgumentBlueprintNode {
  readonly id: string;
  readonly segIndex: number;
  readonly stage: ArgumentBlueprintStage;
  readonly stageLabelHe: string;
  readonly stageLabelEn: string;
  readonly discourseRole: string;
  readonly summaryHe: string;
  readonly heat: number;
  readonly raisedKushyaIds: readonly string[];
  readonly resolvesKushyaIds: readonly string[];
  readonly citationRoles: readonly string[];
  /** True on `yesod` and `tirutz` nodes so Kinyan mode can veil resolutions until clicked. */
  readonly concealInKinyan: boolean;
}

export interface ArgumentBlueprintEdge {
  readonly fromNodeId: string;
  readonly toNodeId: string;
  readonly kind: "discourse_flow" | "kushya_resolution";
  readonly kushyaId?: string;
  readonly labelHe?: string;
}

export interface MaamarArgumentBlueprint {
  readonly maamarId: string;
  readonly nodes: readonly ArgumentBlueprintNode[];
  readonly edges: readonly ArgumentBlueprintEdge[];
  readonly kushyaTethers: readonly {
    readonly kushyaId: string;
    readonly labelHe: string;
    readonly questionHe: string;
    readonly raisedSegIndex: number;
    readonly resolvedSegIndices: readonly number[];
  }[];
}

const BLUEPRINT_STAGE_META: Readonly<
  Record<ArgumentBlueprintStage, { readonly he: string; readonly en: string }>
> = {
  opening: { he: "פתיחה ומקור", en: "Opening Anchor" },
  kushya: { he: "קושיא", en: "Kushya" },
  mashal_makor: { he: "משל / דיוק במקור", en: "Mashal & Source" },
  yesod: { he: "יסוד", en: "Core Yesod" },
  tirutz: { he: "תירוץ", en: "Tirutz" },
  avodah: { he: "עבודה וחתימה", en: "Avodah" },
};

function mapDiscourseRoleToStage(
  discourseRole: string | undefined,
  raisedKushyas: readonly string[],
  resolvedKushyas: readonly string[],
  citationRoles: readonly string[],
): ArgumentBlueprintStage {
  const role = (discourseRole || "").trim();
  if (role === "kushya") return "kushya";
  if (role === "tirutz") return "tirutz";
  if (role === "yesod") return "yesod";
  if (role === "avodah_application" || role === "chasima") return "avodah";
  if (role === "mashal" || role === "diyuk") return "mashal_makor";
  if (role === "opening_quote") {
    if (raisedKushyas.length > 0 && resolvedKushyas.length === 0) return "kushya";
    return "opening";
  }

  // `development` or untagged segment: infer from kushya resolution / citation roles
  if (resolvedKushyas.length > 0 && raisedKushyas.length === 0) return "tirutz";
  if (raisedKushyas.length > 0 && resolvedKushyas.length === 0) return "kushya";
  if (citationRoles.includes("diyuk_wording")) return "mashal_makor";
  if (resolvedKushyas.length > 0) return "tirutz";
  return "yesod";
}

/**
 * Construct an Intra-Maamar *Shakla v'Tarya* Argument Blueprint DAG from
 * `mavo.kushyos`, `resolves_kushya_ids`, `segments[].discourse_role`,
 * citation roles, and per-segment difficulty heat scores.
 */
export function buildMaamarArgumentBlueprint(maamar: Maamar): MaamarArgumentBlueprint {
  const diffProfile = profileMaamarDifficulty(maamar);
  const heatBySeg = new Map<number, number>();
  for (const sh of diffProfile.segmentHeats) {
    heatBySeg.set(sh.segIndex, sh.heat);
  }

  const citsBySeg = new Map<number, Citation[]>();
  for (const c of maamar.citations ?? []) {
    let arr = citsBySeg.get(c.seg_index);
    if (arr === undefined) {
      arr = [];
      citsBySeg.set(c.seg_index, arr);
    }
    arr.push(c);
  }

  const raisedBySeg = new Map<number, string[]>();
  const resolvedBySeg = new Map<number, Set<string>>();
  const kushyaMetaMap = new Map<
    string,
    {
      readonly kushyaId: string;
      readonly labelHe: string;
      readonly questionHe: string;
      readonly raisedSeg: number;
      readonly resolvedSegs: Set<number>;
    }
  >();

  for (const k of maamar.mavo?.kushyos ?? []) {
    let rList = raisedBySeg.get(k.raised_in_seg);
    if (rList === undefined) {
      rList = [];
      raisedBySeg.set(k.raised_in_seg, rList);
    }
    if (!rList.includes(k.kushya_id)) rList.push(k.kushya_id);

    const resolvedSegs = new Set<number>(k.resolved_in_segs);
    for (const rSeg of k.resolved_in_segs) {
      let sSet = resolvedBySeg.get(rSeg);
      if (sSet === undefined) {
        sSet = new Set();
        resolvedBySeg.set(rSeg, sSet);
      }
      sSet.add(k.kushya_id);
    }

    kushyaMetaMap.set(k.kushya_id, {
      kushyaId: k.kushya_id,
      labelHe: k.label_he,
      questionHe: k.question_he,
      raisedSeg: k.raised_in_seg,
      resolvedSegs,
    });
  }

  // Merge segment-level `resolves_kushya_ids` into both maps
  for (const seg of maamar.segments) {
    for (const kid of seg.resolves_kushya_ids ?? []) {
      let sSet = resolvedBySeg.get(seg.seg_index);
      if (sSet === undefined) {
        sSet = new Set();
        resolvedBySeg.set(seg.seg_index, sSet);
      }
      sSet.add(kid);
      kushyaMetaMap.get(kid)?.resolvedSegs.add(seg.seg_index);
    }
  }

  const nodes: ArgumentBlueprintNode[] = [];
  const nodeIdBySeg = new Map<number, string>();

  for (const seg of maamar.segments) {
    if (seg.discourse_role === "year_header") continue;

    const segCits = citsBySeg.get(seg.seg_index) ?? [];
    const citationRoles = [
      ...new Set(segCits.map((c) => c.usage_role).filter((r): r is string => Boolean(r))),
    ];
    const raised = raisedBySeg.get(seg.seg_index) ?? [];
    const resolved = [...(resolvedBySeg.get(seg.seg_index) ?? [])];
    const stage = mapDiscourseRoleToStage(seg.discourse_role, raised, resolved, citationRoles);
    const meta = BLUEPRINT_STAGE_META[stage];

    const subStep = seg.editorial?.sub_segments?.[0]?.step_he;
    const summaryHe =
      (seg.step_he || subStep || "").trim() ||
      seg.source_raw.slice(0, 90).trim();

    const nodeId = `bp-seg-${String(seg.seg_index)}`;
    nodeIdBySeg.set(seg.seg_index, nodeId);

    nodes.push({
      id: nodeId,
      segIndex: seg.seg_index,
      stage,
      stageLabelHe: meta.he,
      stageLabelEn: meta.en,
      discourseRole: seg.discourse_role ?? "development",
      summaryHe,
      heat: heatBySeg.get(seg.seg_index) ?? 0,
      raisedKushyaIds: raised,
      resolvesKushyaIds: resolved,
      citationRoles,
      concealInKinyan: stage === "yesod" || stage === "tirutz",
    });
  }

  const edges: ArgumentBlueprintEdge[] = [];
  for (let i = 0; i + 1 < nodes.length; i++) {
    const cur = nodes[i];
    const nxt = nodes[i + 1];
    if (cur !== undefined && nxt !== undefined) {
      edges.push({
        fromNodeId: cur.id,
        toNodeId: nxt.id,
        kind: "discourse_flow",
      });
    }
  }

  const seenTetherEdges = new Set<string>();
  const kushyaTethers = [...kushyaMetaMap.values()].map((km) => {
    const fromId = nodeIdBySeg.get(km.raisedSeg);
    const resolvedList = [...km.resolvedSegs].sort((a, b) => a - b);
    for (const rSeg of resolvedList) {
      const toId = nodeIdBySeg.get(rSeg);
      if (fromId !== undefined && toId !== undefined && fromId !== toId) {
        const key = `${fromId}=>${toId}:${km.kushyaId}`;
        if (!seenTetherEdges.has(key)) {
          seenTetherEdges.add(key);
          edges.push({
            fromNodeId: fromId,
            toNodeId: toId,
            kind: "kushya_resolution",
            kushyaId: km.kushyaId,
            labelHe: km.labelHe,
          });
        }
      }
    }
    return {
      kushyaId: km.kushyaId,
      labelHe: km.labelHe,
      questionHe: km.questionHe,
      raisedSegIndex: km.raisedSeg,
      resolvedSegIndices: resolvedList,
    };
  });

  return {
    maamarId: maamar.maamar_id,
    nodes,
    edges,
    kushyaTethers,
  };
}
