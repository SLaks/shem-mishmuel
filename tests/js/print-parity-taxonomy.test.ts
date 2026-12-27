/**
 * Hermetic offline unit tests for the 3-Axis Beit Midrash Parallel Taxonomy,
 * Band-2 Biurei HaChassidut Note Formatters, Grouped Segment Hairline Counters,
 * Biographical Bracket Framing, Localized Arc Signatures, and Plugta/Kiyzua Leitner Cards.
 */
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { generateChazarahCardsForMaamar } from "../../web/src/lib/chazarahAndTable.ts";
import {
  biurNoteKindLabelUi,
  formatArcSignatureUi,
  formatBiographicalBracket,
  groupParallelsByStance,
  resolveParallelStance,
  scopeLabelUi,
  stanceLabelUi,
  stratumLabelUi,
  summarizeSegmentStanceCounts,
} from "../../web/src/lib/printParityTaxonomy.ts";
import type { Maamar, Parallel, SelfRef } from "../../web/src/types/corpus.ts";
import {
  SAMPLE_BLUEPRINT_MATCHES,
  SAMPLE_MAAMAR,
  SAMPLE_SUGYA_DOSSIERS,
} from "./fixtures/sampleMaamar.ts";

describe("3-Axis Beit Midrash Parallel Taxonomy & Print-Parity Helpers", () => {
  it("resolves explicit rhetorical_stance and deterministic fallbacks from relationship_type and reliability", () => {
    const explicitPar: Parallel = {
      parallel_id: "p1",
      seg_index: 2,
      rhetorical_stance: "oral_ur_source",
      target_work: { sefer_he: "דגל מחנה אפרים", intellectual_stream: "beshtian_early" },
      sefaria_ref: "Degel Machaneh Ephraim, Vayechi 1",
      display_ref_he: "דגל מחנה אפרים ויחי",
      relationship_type: "parallel_synthesis",
    };
    assert.equal(resolveParallelStance(explicitPar), "oral_ur_source");

    const bioPar: Parallel = {
      parallel_id: "p2",
      seg_index: 2,
      target_work: {
        sefer_he: "תולדות רבינו השפת אמת",
        intellectual_stream: "kotzk_gur_peshischa",
        reliability: "biographical_tradition",
      },
      sefaria_ref: "Otzaria:תולדות השפת אמת#29",
      display_ref_he: "תולדות רבינו השפת אמת עמ׳ כ״ט",
      relationship_type: "parallel_synthesis",
    };
    assert.equal(resolveParallelStance(bioPar), "biographical_vignette");

    const bridgePar: Parallel = {
      parallel_id: "p3",
      seg_index: 2,
      target_work: { sefer_he: "אבני נזר", intellectual_stream: "sochatchov_avnei_nezer" },
      sefaria_ref: "Otzaria:אבני נזר או״ח#34",
      display_ref_he: "אבני נזר או״ח סי׳ ל״ד",
      relationship_type: "halachic_bridge",
    };
    assert.equal(resolveParallelStance(bridgePar), "halachic_aggadic_bridge");
  });

  it("formats bilingual labels and arc signatures without raw underscores or ASCII arrows", () => {
    assert.equal(stanceLabelUi("he", "shared_kushya_divergent_terutz", false), "קושיא משותפת · תירוץ שונה");
    assert.equal(stanceLabelUi("en", "shared_kushya_divergent_terutz", true), "Alt. Terutz");
    assert.equal(stratumLabelUi("he", "polish_pshischa_kotzk_sochatchov").includes("_"), false);
    assert.equal(stratumLabelUi("en", "downstream_reception"), "Downstream Dynasty Reception");
    assert.equal(scopeLabelUi("he", "maamar"), "על כלל המאמר");
    assert.equal(scopeLabelUi("en", "source"), "Source-Scoped");
    assert.equal(biurNoteKindLabelUi("he", "kiyzua_axiom"), "יסוד «כידוע»");
    assert.equal(biurNoteKindLabelUi("en", "philosophical_term"), "Philosophical Term");
    assert.equal(stanceLabelUi("he", "plugta_counter_thesis"), "פלוגתא רעיונית");

    const heArc = formatArcSignatureUi("kushya->yesod->tirutz", "he");
    const enArc = formatArcSignatureUi("kushya->yesod->tirutz", "en");
    assert.equal(heArc, "קושיא ← יסוד ← תירוץ");
    assert.equal(enArc, "Kushya → Yesod → Tirutz");
    assert.equal(heArc.includes("->"), false);
    assert.equal(enArc.includes("->"), false);
  });

  it("summarizes segment parallels and intra-maamar self_refs into <= 4 calm hairline buckets", () => {
    const pars: readonly Parallel[] = [
      {
        parallel_id: "p1",
        seg_index: 2,
        rhetorical_stance: "yesod_lineage",
        target_work: { sefer_he: "שפת אמת" },
        sefaria_ref: "Sefat Emet, Genesis, Vayechi 1:1",
        display_ref_he: "שפת אמת ויחי",
      },
      {
        parallel_id: "p2",
        seg_index: 2,
        rhetorical_stance: "silent_verbal_source",
        target_work: { sefer_he: "אור החיים" },
        sefaria_ref: "Or HaChaim on Genesis 40:14",
        display_ref_he: "אור החיים מ׳:י״ד",
      },
      {
        parallel_id: "p3",
        seg_index: 2,
        rhetorical_stance: "plugta_counter_thesis",
        target_work: { sefer_he: "מי השילוח" },
        sefaria_ref: "Mei HaShiloach, Vayeshev 1",
        display_ref_he: "מי השילוח וישב",
      },
      {
        parallel_id: "p4",
        seg_index: 2,
        rhetorical_stance: "halachic_aggadic_bridge",
        target_work: { sefer_he: "אבני נזר" },
        sefaria_ref: "Otzaria:אבני נזר#1",
        display_ref_he: "אבני נזר",
      },
      {
        parallel_id: "p5",
        seg_index: 2,
        rhetorical_stance: "biographical_vignette",
        target_work: { sefer_he: "תולדות", reliability: "biographical_tradition" },
        sefaria_ref: "Otzaria:תולדות#1",
        display_ref_he: "תולדות",
      },
    ];
    const selfRefs: readonly SelfRef[] = [
      {
        self_ref_id: "sref-knal-1",
        seg_index: 2,
        cue_kind: "same_maamar",
        target_same_maamar: true,
        target_seg_index: 1,
        display_ref_he: "לעיל אות א׳",
      },
    ];
    const buckets = summarizeSegmentStanceCounts(pars, selfRefs, "he");
    assert.ok(buckets.length >= 2 && buckets.length <= 4);
    const [b0, b1] = buckets;
    assert.ok(b0 !== undefined && b1 !== undefined);
    assert.equal(b0.tone, "lineage");
    assert.equal(b0.count, 2);
    assert.equal(b1.tone, "plugta");
    assert.equal(b1.count, 1);
  });

  it("groups CitationSlip parallels deterministically by rhetorical stance and brackets biographical traditions", () => {
    const pars: readonly Parallel[] = [
      {
        parallel_id: "p-comp",
        seg_index: 2,
        rhetorical_stance: "complementary_elaboration",
        target_work: { sefer_he: "פרי צדיק" },
        sefaria_ref: "Pri Tzadik, Vayigash 13",
        display_ref_he: "פרי צדיק ויגש י״ג",
      },
      {
        parallel_id: "p-root",
        seg_index: 2,
        rhetorical_stance: "yesod_lineage",
        target_work: { sefer_he: "שפת אמת" },
        sefaria_ref: "Sefat Emet, Genesis, Vayigash 1",
        display_ref_he: "שפת אמת ויגש",
      },
    ];
    const groups = groupParallelsByStance(pars, "he");
    assert.equal(groups.length, 2);
    const [g0, g1] = groups;
    assert.ok(g0 !== undefined && g1 !== undefined);
    assert.equal(g0.stance, "yesod_lineage");
    assert.equal(g1.stance, "complementary_elaboration");

    assert.equal(formatBiographicalBracket("מסופר על רבי שמחה בונים", true), "[מסופר על רבי שמחה בונים]");
    assert.equal(formatBiographicalBracket("[כבר מוקף]", true), "[כבר מוקף]");
    assert.equal(formatBiographicalBracket("ללא סוגריים", false), "ללא סוגריים");
  });

  it("validates hermetic SugyaDossiers and BlueprintMatches fixtures and Plugta/Kiyzua Chazarah cards", () => {
    const [firstDossier] = SAMPLE_SUGYA_DOSSIERS.dossiers;
    const [firstMatch] = SAMPLE_BLUEPRINT_MATCHES.matches;
    assert.ok(firstDossier !== undefined);
    assert.ok(firstMatch !== undefined);
    assert.equal(firstDossier.primary_maamar_id, SAMPLE_MAAMAR.maamar_id);
    assert.equal(firstMatch.source_maamar_id, SAMPLE_MAAMAR.maamar_id);

    const maamarForCards: Maamar = {
      ...SAMPLE_MAAMAR,
      mavo: { summary_he: "סיכום קצר", kushyos: [] },
      segments: [
        {
          seg_index: 2,
          discourse_role: "yesod",
          source_raw: "אך ידוע דמחול הוא בעיגולים.",
          biur_notes: [
            {
              note_id: "bn-k1",
              kind: "kiyzua_axiom",
              anchor_he: "אך ידוע דמחול הוא בעיגולים",
              explanation_he: "בתענית ל״א ע״א: עתיד הקב״ה לעשות מחול לצדיקים.",
              root_display_he: "תענית ל״א ע״א",
            },
          ],
        },
      ],
      parallels: [
        {
          parallel_id: "par-plugta-1",
          seg_index: 2,
          rhetorical_stance: "shared_kushya_divergent_terutz",
          target_work: { sefer_he: "שפת אמת" },
          sefaria_ref: "Sefat Emet, Genesis, Vayigash 2",
          display_ref_he: "שפת אמת ויגש תרל״ד",
          divergent_terutz_he: "בשפת אמת מבאר שהסתיר עצמו מחמת ענווה יתירה.",
        },
      ],
    };

    const cards = generateChazarahCardsForMaamar(maamarForCards, "2026-12-26T12:00:00.000Z");
    const kinds = new Set(cards.map((c) => c.kind));
    assert.ok(kinds.has("plugta"), "Expected plugta Leitner card");
    assert.ok(kinds.has("kiyzua_axiom"), "Expected kiyzua_axiom Leitner card");
  });
});
