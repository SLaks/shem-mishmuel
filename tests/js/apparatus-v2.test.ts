import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { SAMPLE_GRAPH } from "./fixtures/sampleMaamar.ts";
import { truncateAtWordBoundary } from "../../web/src/utils/format.ts";

import {
  buildDisputationPairs,
  classifyCitationGirsaVariant,
  detectSupercommentaryInfo,
  extractMaamarCorrespondences,
  getSourceCategoryMeta,
  groupExpoundersV2,
  isImplicitAllusionCitation,
  isLiturgyCitation,
  LITURGY_CATEGORY_META,
  partitionCitationsByImplicitTier,
  resolveCitationChronologyTier,
  shouldDisplayCitationAtLens,
  sortSourceCategories,
  type Phase2Citation,
  type Phase2ExpoundingSource,
  type Phase2Maamar,
} from "../../web/src/lib/apparatusV2.ts";
import {
  classifyGirsaVariantKind,
  diffQuoteAgainstSource,
} from "../../web/src/lib/diyukDiff.ts";
import {
  buildCompassEgoGraph,
  buildLineageTriadGenealogyRoots,
  classifyCitationSciteIntent,
  compileGraphTopology,
  formatGenealogyTierTag,
  GENEALOGY_TIER_LABELS_HE,
  inferChronologyTier,
} from "../../web/src/lib/graphQuery.ts";
import type { GraphDocument, Parallel } from "../../web/src/types/corpus.ts";

describe("Phase-1 Nit Fix #1: buildGenealogyRoots accurate chronology tiers (no hardcoded T3)", () => {
  it("resolves Sfas Emes=T6, Maharal/Arizal=T5, Ramban=T4, Zohar=T3, Gemara/Midrash=T2, Tanakh=T1", () => {
    const graphDoc: GraphDocument = {
      lineage_triads: [
        {
          triad_id: "t-sfas-emes",
          maamar_id: "chanukah-5671-01",
          title_he: "אור חנוכה",
          root_nodes: [
            {
              target_sefer_he: "שפת אמת",
              author_he: "רבי יהודה אריה לייב אלתר מגור",
              intellectual_stream: "kotzk_gur_peshischa",
              sefaria_ref: "Sefat Emet, Genesis, For Chanuka 4:12",
              display_ref_he: "שפת אמת, לחנוכה תרל״ד",
            },
          ],
        },
        {
          triad_id: "t-maharal",
          maamar_id: "chanukah-5674-03",
          title_he: "תפארת ישראל",
          root_nodes: [
            {
              target_sefer_he: "תפארת ישראל",
              author_he: "מהר״ל מפראג",
              intellectual_stream: "maharal",
              sefaria_ref: "Tiferet Yisrael 8:2",
              display_ref_he: "תפארת ישראל ח׳:ב׳",
            },
          ],
        },
        {
          triad_id: "t-ramban",
          maamar_id: "vayeshev-5671-01",
          title_he: "רמב״ן על התורה",
          root_nodes: [
            {
              target_sefer_he: "רמב״ן",
              intellectual_stream: "kabbalah_rishonim",
              sefaria_ref: "Ramban on Genesis 37:2",
              display_ref_he: "רמב״ן בראשית ל״ז:ב׳",
            },
          ],
        },
        {
          triad_id: "t-zohar",
          maamar_id: "vayeshev-5672-01",
          title_he: "זוהר הקדוש",
          root_nodes: [
            {
              target_sefer_he: "זוהר",
              intellectual_stream: "kabbalah_rishonim",
              sefaria_ref: "Zohar 1:180a",
              display_ref_he: "זוהר א׳ ק״פ ע״א",
            },
          ],
        },
        {
          triad_id: "t-gemara",
          maamar_id: "chanukah-5672-01",
          title_he: "סוגיית נר חנוכה",
          root_nodes: [
            {
              target_sefer_he: "גמרא שבת",
              sefaria_ref: "Shabbat 21b:2",
              display_ref_he: "שבת כ״א ע״ב",
            },
          ],
        },
        {
          triad_id: "t-midrash",
          maamar_id: "vayeshev-5673-01",
          title_he: "מדרש בראשית רבה",
          root_nodes: [
            {
              target_sefer_he: "בראשית רבה",
              sefaria_ref: "Bereshit Rabbah 84:5",
              display_ref_he: "בראשית רבה פ״ד:ה׳",
            },
          ],
        },
        {
          triad_id: "t-tanakh",
          maamar_id: "vayeshev-5674-01",
          title_he: "פסוק וישב יעקב",
          root_nodes: [
            {
              target_sefer_he: "בראשית",
              sefaria_ref: "Genesis 37:1",
              display_ref_he: "בראשית ל״ז:א׳",
            },
          ],
        },
      ],
    };

    const roots = buildLineageTriadGenealogyRoots(graphDoc);
    const byId = new Map(roots.map((r) => [r.id, r]));

    assert.equal(byId.get("gen-root-t-sfas-emes")?.tier, 6);
    assert.equal(byId.get("gen-root-t-sfas-emes")?.tierLabelHe, GENEALOGY_TIER_LABELS_HE[6]);
    assert.equal(formatGenealogyTierTag(6), "T6 חסידות / אבני נזר");

    assert.equal(byId.get("gen-root-t-maharal")?.tier, 5);
    assert.equal(byId.get("gen-root-t-maharal")?.tierLabelHe, GENEALOGY_TIER_LABELS_HE[5]);
    assert.equal(formatGenealogyTierTag(5), "T5 מהר״ל / האר״י");

    assert.equal(byId.get("gen-root-t-ramban")?.tier, 4);
    assert.equal(byId.get("gen-root-t-ramban")?.tierLabelHe, GENEALOGY_TIER_LABELS_HE[4]);
    assert.equal(formatGenealogyTierTag(4), "T4 ראשונים");

    assert.equal(byId.get("gen-root-t-zohar")?.tier, 3);
    assert.equal(byId.get("gen-root-t-zohar")?.tierLabelHe, GENEALOGY_TIER_LABELS_HE[3]);
    assert.equal(formatGenealogyTierTag(3), "T3 זוהר");

    assert.equal(byId.get("gen-root-t-gemara")?.tier, 2);
    assert.equal(byId.get("gen-root-t-midrash")?.tier, 2);
    assert.equal(formatGenealogyTierTag(2), "T2 חז״ל");

    assert.equal(byId.get("gen-root-t-tanakh")?.tier, 1);
    assert.equal(formatGenealogyTierTag(1), "T1 תנ״ך");

    assert.equal(formatGenealogyTierTag(7), "T7 שם משמואל");

    // Arizal resolves to Tier 5 even under zohar_kabbalah, and early Acharonim resolve to Tier 5 under acharonim_chassidus
    assert.equal(inferChronologyTier("zohar_kabbalah", "Etz Chaim 1:1"), 5);
    assert.equal(inferChronologyTier("acharonim_chassidus", "Or HaChaim on Genesis 37:1"), 5);
    assert.equal(inferChronologyTier("acharonim_chassidus", "Shenei Luchot HaBerit 1:1"), 5);
    assert.equal(inferChronologyTier("acharonim_chassidus", "Shulchan Aruch, Orach Chayim 671:1"), 5);
    assert.equal(inferChronologyTier("acharonim_chassidus", "Sefat Emet, Genesis, For Chanuka 4:12"), 6);

    // Fixture graph.json contract check: Sfas Emes roots must always receive Tier 6 (never Tier 3)
    const sampleRoots = buildLineageTriadGenealogyRoots(SAMPLE_GRAPH);
    const sfasEmesRoots = sampleRoots.filter((r) => r.displayHe.includes("שפת אמת"));
    assert.ok(sfasEmesRoots.length > 0, "Expected Sfas Emes lineage triad in SAMPLE_GRAPH");
    for (const seRoot of sfasEmesRoots) {
      assert.equal(seRoot.tier, 6, `Sfas Emes root ${seRoot.id} must be Tier 6, got ${String(seRoot.tier)}`);
    }
  });
});

describe("Apparatus 2.0: liturgy category, girsa_variant_kind, Expounders 2.0, Disputation & Correspondences", () => {
  it("provides canonical liturgy metadata, detection, sorting, and Tier-4 classification", () => {
    assert.equal(LITURGY_CATEGORY_META.id, "liturgy");
    assert.equal(LITURGY_CATEGORY_META.labelHe, "סידור ופיוט");
    assert.equal(LITURGY_CATEGORY_META.chronologyTier, 4);
    assert.deepEqual(getSourceCategoryMeta("liturgy"), LITURGY_CATEGORY_META);
    assert.equal(inferChronologyTier("liturgy", "Siddur Ashkenaz"), 4);

    const maozCit: Phase2Citation = {
      citation_id: "cit-lit-1",
      seg_index: 2,
      category: "liturgy",
      sefaria_ref: "Siddur Ashkenaz, Weekday, Maariv, Maoz Tzur 1",
      display_ref_he: "מעוז צור ישועתי",
    };
    const implicitAlHanissim: Phase2Citation = {
      citation_id: "cit-lit-2",
      seg_index: 3,
      sefaria_ref: "Siddur Ashkenaz, Al HaNissim",
      display_ref_he: "תפילת על הניסים",
    };
    assert.equal(isLiturgyCitation(maozCit), true);
    assert.equal(isLiturgyCitation(implicitAlHanissim), true);
    assert.equal(resolveCitationChronologyTier(maozCit), 4);
    assert.equal(
      isLiturgyCitation({
        category: "bavli",
        sefaria_ref: "Shabbat 21b:2",
        display_ref_he: "שבת כ״א ע״ב",
      }),
      false,
    );

    const sorted = sortSourceCategories(["acharonim_chassidus", "liturgy", "tanach", "rishonim"]);
    assert.deepEqual(sorted, ["tanach", "liturgy", "rishonim", "acharonim_chassidus"]);
  });

  it("distinguishes blind-verified girsa_variant_kind from deterministic client heuristics", () => {
    // 1. Blind-verified tag takes strict precedence over heuristics
    const verifiedCit: Phase2Citation = {
      citation_id: "cit-g-verified",
      seg_index: 1,
      source_anchor: { char_start: 0, char_end: 20, exact_text: "אין סומא מוליד סומא" },
      canonical_excerpt_he: "אין סומא מוליד סומא",
      diyuk_check: {
        has_verbal_diyuk: true,
        girsa_variant_kind: "intentional_reframe",
      },
    };
    const verifiedRes = classifyCitationGirsaVariant(verifiedCit);
    assert.ok(verifiedRes);
    assert.equal(verifiedRes.kind, "intentional_reframe");
    assert.equal(verifiedRes.provenance, "blind_verified");
    assert.equal(verifiedRes.meta.labelHe, "שינוי מכוון לדרוש");

    // 2. Deterministic heuristic: exact_match
    const exactDiff = diffQuoteAgainstSource("אין סומא מוליד סומא", "אֵין סוּמָא מוֹלִיד סוּמָא");
    const exactRes = classifyGirsaVariantKind(exactDiff);
    assert.ok(exactRes);
    assert.equal(exactRes.kind, "exact_match");
    assert.equal(exactRes.provenance, "deterministic_heuristic");

    // 3. Deterministic heuristic: intentional_reframe via verbal diyuk mismatch
    const diyukDiff = diffQuoteAgainstSource("ויכלו השמים והארץ לבד", "ויכלו השמים והארץ");
    const reframeRes = classifyGirsaVariantKind(diyukDiff, {
      hasVerbalDiyuk: true,
      diyukPhraseInSefaria: false,
    });
    assert.ok(reframeRes);
    assert.equal(reframeRes.kind, "intentional_reframe");
    assert.equal(reframeRes.provenance, "deterministic_heuristic");

    // 4. Deterministic heuristic: alternative_girsa via localized 1-word swap
    const swapDiff = diffQuoteAgainstSource(
      "אין דעתם של בני אדם דומות",
      "אין דעתם של בני אדם שוות",
    );
    const swapRes = classifyGirsaVariantKind(swapDiff);
    assert.ok(swapRes);
    assert.equal(swapRes.kind, "alternative_girsa");
    assert.equal(swapRes.provenance, "deterministic_heuristic");

    // 5. Deterministic heuristic: memory_paraphrase via ellipsis / broader omission
    const memDiff = diffQuoteAgainstSource(
      "ויכלו השמים וגו' ביום השביעי",
      "ויכלו השמים והארץ וכל צבאם ויכל אלהים ביום השביעי מלאכתו אשר עשה",
    );
    const memRes = classifyGirsaVariantKind(memDiff);
    assert.ok(memRes);
    assert.equal(memRes.kind, "memory_paraphrase");
    assert.equal(memRes.provenance, "deterministic_heuristic");

    // 6. Proclitic variant inside surrounding Dibur HaMatchil + trailing clause (Item 35: Rashi Gen 49:4:1)
    const rashiProcliticDiff = diffQuoteAgainstSource(
      "הפחז והבהלה אשר מהרת להראות כעסך כמים הללו הממהרים במרוצתם",
      "פחז כמים. הפחז והבהלה אשר מהרת להראות כעסך כמים הללו הממהרים למרוצתם, לכך אל תותר",
      { trimLongSourceContext: true, contextTokens: 3 },
    );
    const rashiProcliticRes = classifyGirsaVariantKind(rashiProcliticDiff);
    assert.ok(rashiProcliticRes);
    assert.equal(rashiProcliticRes.kind, "alternative_girsa");

    // 7. Verbatim quote inside surrounding Dibur HaMatchil + trailing clause stays exact_match
    const rashiExactDiff = diffQuoteAgainstSource(
      "הפחז והבהלה אשר מהרת להראות כעסך כמים הללו הממהרים למרוצתם",
      "פחז כמים. הפחז והבהלה אשר מהרת להראות כעסך כמים הללו הממהרים למרוצתם, לכך אל תותר",
      { trimLongSourceContext: true, contextTokens: 3 },
    );
    const rashiExactRes = classifyGirsaVariantKind(rashiExactDiff);
    assert.ok(rashiExactRes);
    assert.equal(rashiExactRes.kind, "exact_match");

    // 8. Leading/trailing edge proclitic variant also classifies as alternative_girsa
    const edgeProcliticDiff = diffQuoteAgainstSource(
      "ובתורה הזיין לפניה ולאחריה",
      "דבר אחר: התורה הזיין לפניה ולאחריה, שנאמר סביב לה",
      { trimLongSourceContext: true, contextTokens: 3 },
    );
    const edgeProcliticRes = classifyGirsaVariantKind(edgeProcliticDiff);
    assert.ok(edgeProcliticRes);
    assert.equal(edgeProcliticRes.kind, "alternative_girsa");
  });

  it("groups Expounders 2.0 by stance & Midrash/Rashi supercommentaries and builds 2-column Disputation pairs", () => {
    const expounders: readonly Phase2ExpoundingSource[] = [
      {
        sefaria_ref: "Yefeh To'ar on Bereshit Rabbah 84:5",
        display_he: "יפה תואר על בראשית רבה פ״ד:ה׳",
        relationship_tier: "primary_expounder",
        angle_label_he: "פירוש דברי המדרש",
        one_line_note_he: "חולק ומפרש שהקפידא היתה על יוסף ולא על האחים",
        excerpt_he: "ופירש היפה תואר שהשבטים נתכוונו לשם שמים בבירור הדין.",
        stance: "disagrees",
        supercommentary_of: "Bereshit Rabbah",
        stance_note_he: "היפה תואר מפרש את המדרש בכיוון שונה מהשם משמואל",
        disputed_phrase_he: "בואו ונפזר עצמינו",
      },
      {
        sefaria_ref: "Matnot Kehunah on Bereshit Rabbah 84:5",
        display_he: "מתנות כהונה על בראשית רבה פ״ד:ה׳",
        relationship_tier: "primary_expounder",
        angle_label_he: "ביאור המלות במדרש",
        one_line_note_he: "מרחיב בביאור לשון הפיזור במדרש",
        excerpt_he: "מתנות כהונה: נפזר עצמינו שלא נהיה יחד במקום אחד.",
        stance: "expands",
      },
      {
        sefaria_ref: "Gur Aryeh on Bereishit 37:2",
        display_he: "גור אריה על בראשית ל״ז:ב׳",
        relationship_tier: "primary_expounder",
        angle_label_he: "ביאור דברי רש״י",
        one_line_note_he: "מסכים שפירוד הלבבות נבע ממעלתם השכלית",
        excerpt_he: "גור אריה: בני אדם שכליים קשה להם להתאחד.",
        stance: "agrees",
      },
      {
        sefaria_ref: "Mizrachi on Genesis 37:2",
        display_he: "מזרחי על בראשית ל״ז:ב׳",
        relationship_tier: "parallel_drasha",
        angle_label_he: "הבנת רש״י",
        one_line_note_he: "קריאה מקבילה בפשט דברי רש״י",
        excerpt_he: "הרא״ם: פשט דברי רש״י הוא על דרך הסיפור.",
        stance: "parallel_reading",
      },
    ];

    const [expYefeh, expMatnot, expGur, expMizrachi] = expounders;
    assert.ok(expYefeh && expMatnot && expGur && expMizrachi);
    assert.equal(detectSupercommentaryInfo(expYefeh)?.family, "midrash");
    assert.equal(detectSupercommentaryInfo(expMatnot)?.tagHe, "מתנות כהונה");
    assert.equal(detectSupercommentaryInfo(expGur)?.family, "rashi");
    assert.equal(detectSupercommentaryInfo(expMizrachi)?.tagHe, "מזרחי");

    const grouped = groupExpoundersV2(expounders);
    assert.equal(grouped.hasDisagreements, true);
    assert.deepEqual(grouped.stanceCounts, {
      agrees: 1,
      expands: 1,
      disagrees: 1,
      parallel_reading: 1,
    });
    assert.equal(grouped.supercommentaryGroups.length, 2);
    const [scMidrash, scRashi] = grouped.supercommentaryGroups;
    assert.ok(scMidrash && scRashi);
    assert.equal(scMidrash.family, "midrash");
    assert.equal(scMidrash.items.length, 2);
    assert.equal(scRashi.family, "rashi");
    assert.equal(scRashi.items.length, 2);

    const contrastParallel: Parallel = {
      parallel_id: "par-contrast-se",
      tier: "iyun",
      seg_index: 2,
      dibur_hamatchil_he: "הרגיל בנר",
      target_work: { sefer_he: "שפת אמת", author_he: "רבי יהודה אריה לייב מגור" },
      display_ref_he: "שפת אמת, לחנוכה תרל״ז",
      sefaria_ref: "Sefat Emet, Genesis, For Chanuka 7:6",
      relationship_type: "dialectical_contrast",
      one_line_note_he: "השפת אמת מפרש הרגילות כפשוטה בניגוד להדגשת ההתחדשות בשם משמואל",
      target_excerpt_he: "שעל ידי ההרגל במצוות נעשה כלי לקבל אור התורה.",
    };

    const maamar: Phase2Maamar = {
      maamar_id: "test-disputation",
      volume_id: "bereishis",
      section_id: "vayeshev",
      sequence_in_year: 1,
      year: { hebrew: "תרע״א", numeric: 5671 },
      occasion: { label_he: "שנת תרע״א" },
      title: { header_he: "מאמר בדיקת מחלוקת", dibur_hamatchil_he: "להבין" },
      mavo: {
        summary_he: "סיכום",
        core_yesod: { statement_he: "השם משמואל מבאר את עיקר הפירוד ממעלת השכל" },
      },
      segments: [{ seg_index: 2, source_raw: "והנה דברי המדרש בואו ונפזר עצמינו מבוארים על פי יסוד השבת" }],
      citations: [
        {
          citation_id: "cit-midrash-1",
          seg_index: 2,
          display_ref_he: "בראשית רבה פ״ד:ה׳",
          expounding_sources: expounders,
        },
      ],
      parallels: [contrastParallel],
    };

    const pairs = buildDisputationPairs({ maamar });
    assert.equal(pairs.length, 2);
    const [pairExp, pairPar] = pairs;
    assert.ok(pairExp && pairPar);
    assert.equal(pairExp.sourceKind, "expounder_disagrees");
    assert.equal(pairExp.contrastingView.supercommentaryTagHe, "יפה תואר");
    assert.equal(pairExp.disputedPhraseHe, "בואו ונפזר עצמינו");
    assert.equal(pairPar.sourceKind, "dialectical_contrast_parallel");
    assert.equal(pairPar.contrastingView.workTitleHe, "שפת אמת, לחנוכה תרל״ז");
  });

  it("extracts verified correspondences[] and deterministic structural Halacha<->Chassidus & Mashal<->Nimshal previews", () => {
    // 1. Structural fallback on a maamar without explicit `correspondences[]`
    const structuralMaamar: Phase2Maamar = {
      maamar_id: "struct-corr-1",
      volume_id: "bereishis",
      section_id: "chanukah",
      sequence_in_year: 1,
      year: { hebrew: "תרע״א", numeric: 5671 },
      occasion: { label_he: "חנוכה" },
      title: { header_he: "כבתה אין זקוק לה", dibur_hamatchil_he: "בגמרא" },
      mavo: {
        summary_he: "סיכום",
        core_yesod: {
          statement_he: "ההארה העליונה מאירה בתמידות",
          halacha_to_chassidus_bridge: {
            halachic_topic_he: "כבתה אין זקוק לה",
            source_ref_he: "שבת כ״א ע״ב",
            conceptual_translation_he: "תפקיד האדם רק להסיר המסך מעל האור העליון הדולק לעולם",
          },
        },
      },
      segments: [
        {
          seg_index: 1,
          discourse_role: "yesod",
          source_raw: "והיסוד בזה שהדלקה עושה מצוה ואין זקוק לה אחר שכבתה.",
        },
        {
          seg_index: 2,
          discourse_role: "mashal",
          source_raw:
            "משל למלך שהדליק נר בארמון פנימי והעבד רק פותח את החלון, וכמו כן בעבודת האדם נר חנוכה מגלה את האור הגנוז.",
        },
      ],
      parallels: [
        {
          parallel_id: "par-hc-1",
          tier: "iyun",
          seg_index: 1,
          target_work: { sefer_he: "אבני נזר" },
          display_ref_he: "אבני נזר או״ח ת״קח",
          relationship_type: "halachic_bridge",
          one_line_note_he: "דין הנחה עושה מצוה מתורגם להכשרת הכלי הרוחני",
        },
        {
          parallel_id: "par-hc-2",
          tier: "iyun",
          seg_index: 1,
          target_work: { sefer_he: "אבני נזר" },
          display_ref_he: "אבני נזר או״ח ת״קט",
          relationship_type: "halacha_to_chassidus_bridge",
          one_line_note_he: "גדר הדלקת נר חנוכה כביטוי להתעוררות פנימית",
        },
      ],
    };

    const structCards = extractMaamarCorrespondences(structuralMaamar);
    assert.equal(structCards.length, 2);
    const hcCard = structCards.find((c) => c.kind === "halacha_chassidus");
    const mnCard = structCards.find((c) => c.kind === "mashal_nimshal");
    assert.ok(hcCard);
    assert.equal(hcCard.provenance, "structural");
    assert.equal(hcCard.pairs.length, 3);
    assert.equal(hcCard.rightColumnLabelHe, "הלכה");
    assert.equal(hcCard.leftColumnLabelHe, "חסידות");

    assert.ok(mnCard);
    assert.equal(mnCard.provenance, "structural");
    assert.equal(mnCard.pairs.length, 1);
    const mnPair0 = mnCard.pairs[0];
    assert.ok(mnPair0);
    assert.equal(mnPair0.segIndex, 2);
    assert.ok(mnPair0.sourceClauseHe.includes("משל למלך"));
    assert.ok(mnPair0.targetClauseHe.includes("וכמו כן"));

    // 2. Verified `correspondences[]` takes precedence and tags `provenance: "verified"`
    const verifiedMaamar: Phase2Maamar = {
      ...structuralMaamar,
      maamar_id: "verified-corr-1",
      correspondences: [
        {
          kind: "halacha_chassidus",
          title_he: "מיפוי מאומת: הדלקה מול הנחה",
          verified_by: "blind-mashgiach-s2",
          pairs: [
            {
              source_he: "הדלקה עושה מצוה",
              target_he: "עיקר העבודה בהסרת ההסתר",
              seg_index: 1,
            },
          ],
        },
      ],
    };
    const verifiedCards = extractMaamarCorrespondences(verifiedMaamar);
    const vHc = verifiedCards.find((c) => c.kind === "halacha_chassidus");
    assert.ok(vHc);
    assert.equal(vHc.provenance, "verified");
    assert.equal(vHc.verifiedBy, "blind-mashgiach-s2");
    assert.equal(vHc.pairs.length, 1);
  });

  it("supports Scite qualifies_scope & reinterprets_baal_drush, cross_year/calendar_bridge compass edges, and implicit_allusion Tier-2 lens filter", () => {
    assert.equal(
      classifyCitationSciteIntent({
        citation_mode: "direct_quote",
        usage_role: "qualifies_scope",
      }),
      "qualifies_scope",
    );
    assert.equal(
      classifyCitationSciteIntent({
        citation_mode: "paraphrase",
        usage_role: "reinterprets_baal_drush",
      }),
      "reinterprets_baal_drush",
    );
    assert.equal(
      classifyCitationSciteIntent({
        citation_mode: "direct_quote",
        usage_role: "proof_text",
        scite_intent: "qualifies_scope",
      }),
      "qualifies_scope",
    );

    // Topology with cross_year_evolution & calendar_bridge edges
    const topo = compileGraphTopology({
      total_maamarim: 50,
      node_kinds: ["Maamar"],
      edge_kinds: ["cross_year_evolution", "calendar_bridge"],
      nodes: [
        { idx: 0, node_id: "vayeshev-5671-01", kind: 0, label_he: "וישב תרע״א", year: 5671, df: 1 },
        { idx: 1, node_id: "vayeshev-5676-01", kind: 0, label_he: "וישב תרע״ו", year: 5676, df: 1 },
        { idx: 2, node_id: "vayeshev-5681-01", kind: 0, label_he: "וישב תרפ״א", year: 5681, df: 1 },
        { idx: 3, node_id: "chanukah-5676-01", kind: 0, label_he: "חנוכה תרע״ו", year: 5676, df: 1 },
      ],
      edges: [
        { src: 0, dst: 1, kind: 0, verified: true },
        { src: 1, dst: 2, kind: 0, verified: false },
        { src: 1, dst: 3, kind: 1, verified: false },
      ],
    });
    const ego = buildCompassEgoGraph(topo, "vayeshev-5676-01");
    const earlierNode = ego.right.find((n) => n.nodeId === "vayeshev-5671-01");
    const laterNode = ego.left.find((n) => n.nodeId === "vayeshev-5681-01");
    const bridgeNode = ego.bottom.find((n) => n.nodeId === "chanukah-5676-01");

    assert.ok(earlierNode && laterNode && bridgeNode);
    assert.equal(earlierNode.edgeKind, "cross_year_evolution");
    assert.equal(earlierNode.strokeStyle, "solid");
    assert.equal(laterNode.edgeKind, "cross_year_evolution");
    assert.equal(laterNode.strokeStyle, "dashed");
    assert.equal(bridgeNode.edgeKind, "calendar_bridge");
    assert.equal(bridgeNode.strokeStyle, "dashed");

    // Implicit-allusion Tier-2 lens filter
    const implicitCit: Pick<Phase2Citation, "citation_id" | "citation_mode"> = {
      citation_id: "c2",
      citation_mode: "implicit_allusion",
    };
    const cits: readonly Pick<Phase2Citation, "citation_id" | "citation_mode">[] = [
      { citation_id: "c1", citation_mode: "direct_quote" },
      implicitCit,
    ];
    assert.equal(isImplicitAllusionCitation(implicitCit), true);
    assert.equal(shouldDisplayCitationAtLens(implicitCit, 1), false);
    assert.equal(shouldDisplayCitationAtLens(implicitCit, 2), false);
    assert.equal(shouldDisplayCitationAtLens(implicitCit, 3), true);
    assert.equal(shouldDisplayCitationAtLens(implicitCit, 4), true);

    const atLens2 = partitionCitationsByImplicitTier(cits, 2);
    assert.equal(atLens2.visibleCitations.length, 1);
    assert.equal(atLens2.implicitAllusions.length, 1);

    const atLens3 = partitionCitationsByImplicitTier(cits, 3);
    assert.equal(atLens3.visibleCitations.length, 2);
  });

  it("truncateAtWordBoundary snaps pointed Hebrew excerpts cleanly without splitting nikud", () => {
    const pointed = "וְהִנֵּה הָעִנְיָן שֶׁל פַּךְ הַשֶּׁמֶן הוּא עִנְיָן גָּדוֹל מְאֹד";
    const short = truncateAtWordBoundary(pointed, 200);
    assert.equal(short, pointed);

    const cut = truncateAtWordBoundary(pointed, 22);
    assert.ok(cut.endsWith("…"));
    assert.ok(pointed.startsWith(cut.slice(0, -1)));
    assert.equal(pointed[cut.length - 1], " ");
  });
});
