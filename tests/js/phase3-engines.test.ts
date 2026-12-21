import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  filterMusagim,
  findMusagForCandidates,
  type BiureiMusagimDocument,
} from "../../web/src/lib/biureiMusagim.ts";
import {
  LEITNER_INTERVAL_DAYS,
  exportSefariaSourceSheetJson,
  exportStudyTableMarkdown,
  generateChazarahCardsForMaamar,
  getDueChazarahCards,
  linearizeStudyTableItems,
  rateChazarahCard,
  type StudyTableItem,
} from "../../web/src/lib/chazarahAndTable.ts";
import { SAMPLE_MAAMAR } from "./fixtures/sampleMaamar.ts";

const SAMPLE_MUSAGIM_DOC: BiureiMusagimDocument = {
  schema_version: "1.0.0",
  generated_at: "2026-01-01T00:00:00Z",
  stats: {
    total_musagim: 2,
    total_root_sources: 2,
    verified_root_sources: 2,
    total_corpus_occurrences: 15,
    domains: { kabbalah: 1, lomdus: 1 },
  },
  musagim: [
    {
      musag_id: "tzimtzum",
      term_he: "צמצום",
      term_pointed_he: "צִמְצוּם",
      translit_en: "Tzimtzum",
      title_en: "Contraction",
      domain: "kabbalah",
      aliases_he: ["מצמצם"],
      plain_intuition_he: "כיווץ האור כדי שהכלי יוכל להכילו.",
      plain_intuition_en: "Focusing light so a finite vessel can receive it.",
      sochatchov_angle_he: "כלי עבודת השכל והרצון.",
      sochatchov_angle_en: "Disciplined focus of intellect and will.",
      root_sources: [
        {
          sefaria_ref: "Etz Chaim 1:1",
          display_ref_he: "עץ חיים א, א",
          work_he: "עץ חיים",
          work_en: "Etz Chaim",
          note_he: "יסוד הצמצום.",
          note_en: "Root of tzimtzum.",
          verified_in_sqlite: true,
          chronology_tier: 5,
        },
      ],
      related_musag_ids: [],
      corpus_count: 10,
      corpus_occurrences: [],
    },
    {
      musag_id: "tumah_dechuyah",
      term_he: "טומאה דחויה",
      term_pointed_he: "טֻמְאָה דְּחוּיָה",
      translit_en: "Tumah Dechuyah",
      title_en: "Overridden Impurity",
      domain: "lomdus",
      aliases_he: ["הותרה בציבור"],
      plain_intuition_he: "מחלוקת אם טומאה בציבור הותרה או דחויה.",
      plain_intuition_en: "Debate whether communal impurity is lifted or overridden.",
      sochatchov_angle_he: "יסוד חנוכה ונס פך השמן.",
      sochatchov_angle_en: "Key to Chanukah oil miracle.",
      root_sources: [
        {
          sefaria_ref: "Yoma 6b",
          display_ref_he: "יומא ו ע״ב",
          work_he: "תלמוד בבלי",
          work_en: "Talmud Bavli",
          note_he: "סוגיית טומאה בציבור.",
          note_en: "Sugya of communal impurity.",
          verified_in_sqlite: true,
          chronology_tier: 2,
        },
      ],
      related_musag_ids: [],
      corpus_count: 5,
      corpus_occurrences: [],
    },
  ],
};

describe("Phase 3: Biurei Musagim matching & filtering", () => {
  it("matches exact terms, aliases, and compound words", () => {
    const m1 = findMusagForCandidates(SAMPLE_MUSAGIM_DOC, ["צמצום"]);
    assert.equal(m1?.musag_id, "tzimtzum");

    const m2 = findMusagForCandidates(SAMPLE_MUSAGIM_DOC, ["מצמצם"]);
    assert.equal(m2?.musag_id, "tzimtzum");

    const m3 = findMusagForCandidates(SAMPLE_MUSAGIM_DOC, ["דחויה"]);
    assert.equal(m3?.musag_id, "tumah_dechuyah");

    const miss = findMusagForCandidates(SAMPLE_MUSAGIM_DOC, ["מילהלאקיימת"]);
    assert.equal(miss, null);
  });

  it("filters by domain and bilingual query", () => {
    assert.equal(filterMusagim(SAMPLE_MUSAGIM_DOC, "", "kabbalah").length, 1);
    assert.equal(filterMusagim(SAMPLE_MUSAGIM_DOC, "Chanukah", "all").length, 1);
    assert.equal(filterMusagim(SAMPLE_MUSAGIM_DOC, "צמצום", "all").length, 1);
  });
});

describe("Phase 3: Quiet Pre-Shabbos Chazarah Leitner engine", () => {
  it("generates deterministic cards from SAMPLE_MAAMAR and schedules via Leitner boxes", () => {
    const baseIso = "2026-01-01T12:00:00.000Z";
    const cards = generateChazarahCardsForMaamar(SAMPLE_MAAMAR, baseIso);
    assert.ok(cards.length >= 1 && cards.length <= 3);
    const first = cards[0];
    assert.ok(first !== undefined);
    assert.equal(first.box, 0);

    // Not due immediately at baseIso (due +1d)
    assert.equal(getDueChazarahCards(cards, baseIso).length, 0);

    // Due after 2 days
    const afterTwoDays = "2026-01-03T12:00:00.000Z";
    assert.equal(getDueChazarahCards(cards, afterTwoDays).length, cards.length);

    // Advancing through boxes: 0 -> 1 (+7d) -> 2 (+30d) -> 3 (+354d) -> capped at 3
    const b1 = rateChazarahCard(first, "remembered", afterTwoDays);
    assert.equal(b1.box, 1);
    const deltaDays1 = Math.round((Date.parse(b1.dueAt) - Date.parse(afterTwoDays)) / 86_400_000);
    assert.equal(deltaDays1, LEITNER_INTERVAL_DAYS[1]);

    const b2 = rateChazarahCard(b1, "remembered", afterTwoDays);
    assert.equal(b2.box, 2);
    const b3 = rateChazarahCard(b2, "remembered", afterTwoDays);
    assert.equal(b3.box, 3);
    const b4 = rateChazarahCard(b3, "remembered", afterTwoDays);
    assert.equal(b4.box, 3);

    // Review again resets gently to box 0 (+1d)
    const reset = rateChazarahCard(b3, "review_again", afterTwoDays);
    assert.equal(reset.box, 0);
  });
});

describe("Phase 3: Study Table RTL linearization & Sefaria/Markdown export", () => {
  const sampleItems: readonly StudyTableItem[] = [
    {
      id: "left-top",
      kind: "citation",
      maamarId: "vayeshev-5671-01",
      segIndex: 1,
      titleHe: "זוהר וישב",
      textHe: "אור פנימי ואור מקיף",
      sourceRef: "Zohar 1:183b",
      sourceRefHe: "זוהר ח״א קפג ע״ב",
      x: 150,
      y: 30,
      order: 0,
      createdAt: "2026-01-01T00:00:00Z",
    },
    {
      id: "right-top",
      kind: "segment",
      maamarId: "vayeshev-5671-01",
      segIndex: 1,
      titleHe: "פתיחת המאמר",
      textHe: "וישב יעקב בארץ מגורי אביו",
      x: 720,
      y: 40,
      order: 1,
      createdAt: "2026-01-01T00:01:00Z",
    },
    {
      id: "bottom-row",
      kind: "note",
      maamarId: "vayeshev-5671-01",
      segIndex: 2,
      titleHe: "הערה אישית",
      textHe: "להשוות לשפת אמת תרמ״ב",
      x: 680,
      y: 260,
      order: 2,
      createdAt: "2026-01-01T00:02:00Z",
    },
  ];

  it("linearizes RTL right-to-left within bands on pinboard and by order on tray", () => {
    const pinboard = linearizeStudyTableItems(sampleItems, "pinboard");
    assert.deepEqual(
      pinboard.map((i) => i.id),
      ["right-top", "left-top", "bottom-row"],
    );

    const tray = linearizeStudyTableItems(sampleItems, "tray");
    assert.deepEqual(
      tray.map((i) => i.id),
      ["left-top", "right-top", "bottom-row"],
    );
  });

  it("exports valid Markdown and Sefaria Source Sheet JSON", () => {
    const md = exportStudyTableMarkdown(sampleItems, "שיעור וישב", "he", "pinboard");
    assert.ok(md.includes("# שיעור וישב"));
    assert.ok(md.includes("1. פתיחת המאמר"));
    assert.ok(md.includes("2. זוהר וישב (זוהר ח״א קפג ע״ב)"));

    const sheet = exportSefariaSourceSheetJson(sampleItems, "שיעור וישב", "pinboard");
    assert.equal(sheet.title, "שיעור וישב");
    assert.equal(sheet.status, "unlisted");
    assert.equal(sheet.sources.length, 3);
    const s0 = sheet.sources[0];
    const s1 = sheet.sources[1];
    assert.ok(s0 !== undefined);
    assert.ok(s1 !== undefined);
    assert.equal(s0.outsideText?.includes("פתיחת המאמר"), true);
    assert.equal(s1.ref, "Zohar 1:183b");
    assert.equal(s1.heRef, "זוהר ח״א קפג ע״ב");
  });
});
