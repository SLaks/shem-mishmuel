/**
 * Pure TypeScript engines for:
 *   1. Quiet Pre-Shabbos Spaced *Chazarah* (Leitner intervals: 1d -> 7d -> 30d -> 354d; zero XP/streaks).
 *   2. Desktop Study Table (*Shulchan Limud*) Pinboard + RTL Linearizer + Markdown & Sefaria Source-Sheet JSON Exporters.
 */

import type { Maamar, UiLang } from "../types/corpus.ts";

/* --------------------------------------------------------------------------
   1. Quiet Pre-Shabbos Spaced Chazarah (Leitner Engine)
   -------------------------------------------------------------------------- */

export type ChazarahCardKind = "kushya" | "yesod" | "mashal" | "plugta" | "lineage" | "kiyzua_axiom";

export type ChazarahBox = 0 | 1 | 2 | 3;

export interface ChazarahCard {
  readonly cardId: string;
  readonly maamarId: string;
  readonly maamarTitleHe: string;
  readonly sectionId: string;
  readonly segIndex: number;
  readonly kind: ChazarahCardKind;
  readonly promptHe: string;
  readonly answerHe: string;
  readonly box: ChazarahBox;
  readonly dueAt: string;
  readonly lastReviewedAt: string | null;
  readonly createdAt: string;
}

/** Calm Leitner spacing in days: 1 day -> 1 week -> 1 month -> next annual parsha cycle (354d). */
export const LEITNER_INTERVAL_DAYS: readonly [number, number, number, number] = [1, 7, 30, 354];

function addDaysIso(baseIso: string, days: number): string {
  const ms = Date.parse(baseIso);
  const safeMs = Number.isFinite(ms) ? ms : Date.now();
  return new Date(safeMs + days * 86_400_000).toISOString();
}

/**
 * Deterministically derive 2-3 calm retrieval cards from a learned `Maamar`:
 *   - Up to 2 *Kushyos* (`mavo.kushyos`) paired with their resolving segment / `core_yesod`
 *   - Core *Yesod* (`mavo.core_yesod.thesis_he` + `avodah_he`)
 *   - *Mashal* (`mavo.mashal` or first `mashal` segment) if present
 */
export function generateChazarahCardsForMaamar(
  maamar: Maamar,
  nowIso: string = new Date().toISOString(),
): readonly ChazarahCard[] {
  const cards: ChazarahCard[] = [];
  const titleHe = maamar.title.header_he || maamar.title.dibur_hamatchil_he || maamar.maamar_id;
  const sectionId = maamar.section_id || "";
  const dueAt = addDaysIso(nowIso, LEITNER_INTERVAL_DAYS[0]);
  const mavo = maamar.mavo;

  const yesodThesis = (mavo?.core_yesod?.statement_he ?? "").trim();
  const avodahSeg = maamar.segments.find(
    (s) => s.discourse_role === "avodah" && (s.step_he ?? "").trim() !== "",
  );
  const avodahHe = (avodahSeg?.step_he ?? "").trim();

  // 1. Kushya cards (up to 2)
  const kushyos = mavo?.kushyos ?? [];
  for (let i = 0; i < Math.min(2, kushyos.length); i += 1) {
    const k = kushyos[i];
    if (!k?.question_he.trim()) continue;
    const resolvedSegNum = k.resolved_in_segs[0] ?? k.raised_in_seg;
    const resolvedSeg = maamar.segments.find((s) => s.seg_index === resolvedSegNum);
    const answerHe =
      yesodThesis ||
      resolvedSeg?.step_he?.trim() ||
      (mavo?.summary_he ?? "").trim();
    if (!answerHe) continue;
    cards.push({
      cardId: `${maamar.maamar_id}:kushya:${String(i + 1)}`,
      maamarId: maamar.maamar_id,
      maamarTitleHe: titleHe,
      sectionId,
      segIndex: k.raised_in_seg > 0 ? k.raised_in_seg : 1,
      kind: "kushya",
      promptHe: k.question_he.trim(),
      answerHe,
      box: 0,
      dueAt,
      lastReviewedAt: null,
      createdAt: nowIso,
    });
  }

  // 2. Core Yesod -> Avodah card
  if (yesodThesis !== "") {
    const promptHe = `מהו היסוד המרכזי במאמר ״${titleHe}״?`;
    const answerHe = avodahHe !== "" ? `${yesodThesis} · עבודה: ${avodahHe}` : yesodThesis;
    cards.push({
      cardId: `${maamar.maamar_id}:yesod:1`,
      maamarId: maamar.maamar_id,
      maamarTitleHe: titleHe,
      sectionId,
      segIndex: 1,
      kind: "yesod",
      promptHe,
      answerHe,
      box: 0,
      dueAt,
      lastReviewedAt: null,
      createdAt: nowIso,
    });
  }

  // 3. Mashal card (if a segment has discourse_role === "mashal" and step_he)
  const mashalSeg = maamar.segments.find(
    (s) => s.discourse_role === "mashal" && (s.step_he ?? "").trim() !== "",
  );
  if (mashalSeg !== undefined && cards.length < 3) {
    cards.push({
      cardId: `${maamar.maamar_id}:mashal:${String(mashalSeg.seg_index)}`,
      maamarId: maamar.maamar_id,
      maamarTitleHe: titleHe,
      sectionId,
      segIndex: mashalSeg.seg_index,
      kind: "mashal",
      promptHe: `מהו המשל והנמשל באות ${String(mashalSeg.seg_index)} במאמר ״${titleHe}״?`,
      answerHe: (mashalSeg.step_he ?? "").trim(),
      box: 0,
      dueAt,
      lastReviewedAt: null,
      createdAt: nowIso,
    });
  }

  // 4. Dialectical Plugta card (if a parallel carries plugta_counter_thesis or shared_kushya_divergent_terutz)
  const plugtaPar = (maamar.parallels ?? []).find(
    (p) =>
      p.rhetorical_stance === "plugta_counter_thesis" ||
      p.rhetorical_stance === "shared_kushya_divergent_terutz" ||
      p.relationship_type === "dialectical_contrast",
  );
  if (plugtaPar !== undefined && cards.length < 4) {
    const pWork = plugtaPar.display_ref_he || plugtaPar.target_work.sefer_he;
    const pAns = (
      plugtaPar.divergent_terutz_he ||
      plugtaPar.one_line_note_he ||
      plugtaPar.footnote_he ||
      ""
    ).trim();
    if (pAns !== "") {
      cards.push({
        cardId: `${maamar.maamar_id}:plugta:${plugtaPar.parallel_id}`,
        maamarId: maamar.maamar_id,
        maamarTitleHe: titleHe,
        sectionId,
        segIndex: plugtaPar.seg_index,
        kind: "plugta",
        promptHe:
          plugtaPar.shared_kushya_he?.trim() ||
          `במה חולק או נבדל ${pWork} ממהלך השם משמואל במאמר ״${titleHe}״?`,
        answerHe: pAns,
        box: 0,
        dueAt,
        lastReviewedAt: null,
        createdAt: nowIso,
      });
    }
  }

  // 5. Kiyzua Axiom / Lineage card (if a segment has a Band-2 kiyzua_axiom note or halachic bridge)
  const kiyzuaSeg = maamar.segments.find((s) =>
    (s.biur_notes ?? []).some((bn) => bn.kind === "kiyzua_axiom"),
  );
  const kiyzuaNote = kiyzuaSeg?.biur_notes?.find((bn) => bn.kind === "kiyzua_axiom");
  if (kiyzuaSeg !== undefined && kiyzuaNote !== undefined && cards.length < 4) {
    cards.push({
      cardId: `${maamar.maamar_id}:kiyzua:${kiyzuaNote.note_id}`,
      maamarId: maamar.maamar_id,
      maamarTitleHe: titleHe,
      sectionId,
      segIndex: kiyzuaSeg.seg_index,
      kind: "kiyzua_axiom",
      promptHe: `מהו היסוד המובלע בלשון ״${kiyzuaNote.anchor_he}״ באות ${String(kiyzuaSeg.seg_index)}?`,
      answerHe: kiyzuaNote.explanation_he,
      box: 0,
      dueAt,
      lastReviewedAt: null,
      createdAt: nowIso,
    });
  }

  return cards.slice(0, 4);
}

/** Advance or gently reset a Leitner *Chazarah* card with zero gamification. */
export function rateChazarahCard(
  card: ChazarahCard,
  rating: "remembered" | "review_again",
  nowIso: string = new Date().toISOString(),
): ChazarahCard {
  const nextBox: ChazarahBox =
    rating === "remembered"
      ? (Math.min(3, card.box + 1) as ChazarahBox)
      : 0;
  const intervalDays = LEITNER_INTERVAL_DAYS[nextBox];
  return {
    ...card,
    box: nextBox,
    dueAt: addDaysIso(nowIso, intervalDays),
    lastReviewedAt: nowIso,
  };
}

/** Return cards currently due for calm review, oldest due first. */
export function getDueChazarahCards(
  cards: readonly ChazarahCard[],
  nowIso: string = new Date().toISOString(),
): readonly ChazarahCard[] {
  const nowMs = Date.parse(nowIso);
  const cutoff = Number.isFinite(nowMs) ? nowMs : Date.now();
  return cards
    .filter((c) => {
      const dueMs = Date.parse(c.dueAt);
      return !Number.isFinite(dueMs) || dueMs <= cutoff;
    })
    .sort((a, b) => a.dueAt.localeCompare(b.dueAt));
}

/* --------------------------------------------------------------------------
   2. Study Table (שולחן לימוד) Pinboard, RTL Linearizer & Exporters
   -------------------------------------------------------------------------- */

export type StudyTableItemKind = "segment" | "citation" | "iyun" | "kushya" | "note";

export interface StudyTableItem {
  readonly id: string;
  readonly kind: StudyTableItemKind;
  readonly maamarId: string;
  readonly segIndex: number;
  readonly titleHe: string;
  readonly textHe: string;
  readonly sourceRef?: string;
  readonly sourceRefHe?: string;
  readonly rhetoricalStanceLabel?: string;
  readonly url?: string;
  /** Desktop pinboard X coordinate (0..1000 RTL workspace units; higher X = further right). */
  readonly x: number;
  /** Desktop pinboard Y coordinate (0..1000 workspace units; lower Y = higher up). */
  readonly y: number;
  /** Explicit sequential order used in mobile vertical tray. */
  readonly order: number;
  readonly createdAt: string;
}

/**
 * Linearize Study Table cards into reading order:
 *   - `"pinboard"` mode (desktop): top-to-bottom in `110px` vertical bands, right-to-left (descending `x`) within each band.
 *   - `"tray"` mode (mobile): ascending explicit `order`.
 */
export function linearizeStudyTableItems(
  items: readonly StudyTableItem[],
  mode: "pinboard" | "tray" = "pinboard",
): readonly StudyTableItem[] {
  const copy = [...items];
  if (mode === "tray") {
    return copy.sort((a, b) => {
      if (a.order !== b.order) return a.order - b.order;
      return a.createdAt.localeCompare(b.createdAt);
    });
  }
  const BAND_H = 110;
  return copy.sort((a, b) => {
    const bandA = Math.floor(Math.max(0, a.y) / BAND_H);
    const bandB = Math.floor(Math.max(0, b.y) / BAND_H);
    if (bandA !== bandB) return bandA - bandB;
    // RTL reading order: higher X (rightmost) comes first
    if (b.x !== a.x) return b.x - a.x;
    return a.order - b.order;
  });
}

/** Export linearized Study Table items to clean Markdown with attribution. */
export function exportStudyTableMarkdown(
  items: readonly StudyTableItem[],
  sheetTitle: string,
  uiLang: UiLang = "he",
  mode: "pinboard" | "tray" = "pinboard",
): string {
  const ordered = linearizeStudyTableItems(items, mode);
  const title = sheetTitle.trim() || (uiLang === "en" ? "Shem MiShmuel Study Sheet" : "דף מקורות — שם משמואל");
  const lines: string[] = [`# ${title}`, ""];

  for (let i = 0; i < ordered.length; i += 1) {
    const item = ordered[i];
    if (item === undefined) continue;
    const refPart = [item.sourceRefHe || item.sourceRef || "", item.rhetoricalStanceLabel || ""]
      .filter(Boolean)
      .join(" · ");
    const heading = refPart ? `${String(i + 1)}. ${item.titleHe} (${refPart})` : `${String(i + 1)}. ${item.titleHe}`;
    lines.push(`## ${heading}`);
    lines.push("");
    lines.push(`> ${item.textHe.replace(/\n+/g, "\n> ")}`);
    if (item.url) {
      lines.push("");
      lines.push(`[${uiLang === "en" ? "Open source" : "קישור למקור"}](${item.url})`);
    }
    lines.push("");
  }

  lines.push("---");
  lines.push(
    uiLang === "en"
      ? "_Exported from Shem MiShmuel Study Table. Classical texts via Sefaria / public-domain pre-1932 editions._"
      : "_יוצא מתוך שולחן הלימוד של שם משמואל. המקורות על פי ספאריא ודפוסים פתוחים._",
  );
  return lines.join("\n");
}

export interface SefariaSourceSheetEntry {
  readonly ref?: string;
  readonly heRef?: string;
  readonly text?: {
    readonly he: string;
    readonly en: string;
  };
  readonly outsideText?: string;
}

export interface SefariaSourceSheetDocument {
  readonly title: string;
  readonly status: "unlisted";
  readonly options: {
    readonly language: "hebrew";
    readonly layout: "stacked";
    readonly numbered: 1;
  };
  readonly sources: readonly SefariaSourceSheetEntry[];
}

/**
 * Export linearized Study Table items as a valid Sefaria Source Sheet JSON document.
 * Citations with a `sourceRef` emit Sefaria `ref` blocks; segments/kushyos/notes emit `outsideText` blocks.
 */
export function exportSefariaSourceSheetJson(
  items: readonly StudyTableItem[],
  sheetTitle: string,
  mode: "pinboard" | "tray" = "pinboard",
): SefariaSourceSheetDocument {
  const ordered = linearizeStudyTableItems(items, mode);
  const title = sheetTitle.trim() || "דף מקורות — שם משמואל";
  const sources: SefariaSourceSheetEntry[] = ordered.map((item) => {
    if (item.sourceRef && item.sourceRef.trim() !== "") {
      return {
        ref: item.sourceRef.trim(),
        heRef: (item.sourceRefHe || item.titleHe).trim(),
        text: {
          he: item.textHe.trim(),
          en: "",
        },
      };
    }
    return {
      outsideText: `${item.titleHe.trim()}\n\n${item.textHe.trim()}`,
    };
  });

  return {
    title,
    status: "unlisted",
    options: {
      language: "hebrew",
      layout: "stacked",
      numbered: 1,
    },
    sources,
  };
}
