import assert from "node:assert/strict";
import fs from "node:fs";
import { describe, it } from "node:test";

import {
  buildNoteToNotePointers,
  detectDiscoursePivots,
  DISCOURSE_PIVOT_CUES,
  mapLegacyStudyModeToLens,
  parseReadingLensFromParams,
  parseReadingLensToken,
  partitionMaamarApparatus,
  profileMaamarDifficulty,
  profileSegmentDifficulty,
  profileTocStatsTimeBucket,
  READING_LENS_STOPS,
  resolveReadingLensCapabilities,
  serializeReadingLensToParams,
  type ReadingLensLevel,
} from "../../web/src/lib/readingLens.ts";
import { stripHebrewDiacritics } from "../../web/src/lib/diyukDiff.ts";
import type { Citation, Maamar, Segment } from "../../web/src/types/corpus.ts";

describe("5-Level Reading Lens model & backward-compatible URL mapping", () => {
  it("exposes all 5 stops in ascending order with inline step_he ON by default for lens >= 1", () => {
    assert.equal(READING_LENS_STOPS.length, 5);
    assert.deepEqual(
      READING_LENS_STOPS.map((s) => s.id),
      ["daf_naki", "biur", "makor_tziyun", "beit_midrash", "critical"],
    );

    const c0 = resolveReadingLensCapabilities(0);
    assert.equal(c0.showNikud, false);
    assert.equal(c0.showInlineSubheadings, false);
    assert.equal(c0.showCitations, false);
    assert.equal(c0.showParallels, false);
    assert.equal(c0.showTypos, false);

    // Even if user passes showInlineSubheadings: true, 0 (daf_naki) stays clean
    assert.equal(resolveReadingLensCapabilities(0, { showInlineSubheadings: true }).showInlineSubheadings, false);

    const c1 = resolveReadingLensCapabilities(1);
    assert.equal(c1.showNikud, true);
    assert.equal(c1.showPunct, true);
    assert.equal(c1.showRasheiTevos, true);
    assert.equal(c1.showGlosses, true);
    assert.equal(c1.showInlineSubheadings, true);
    assert.equal(c1.showCitations, false);

    // User can explicitly opt out of inline subheadings at lens >= 1
    assert.equal(
      resolveReadingLensCapabilities(2, { showInlineSubheadings: false }).showInlineSubheadings,
      false,
    );

    const c2 = resolveReadingLensCapabilities(2);
    assert.equal(c2.showCitations, true);
    assert.equal(c2.showParallels, false);

    const c3 = resolveReadingLensCapabilities(3);
    assert.equal(c3.showParallels, true);
    assert.equal(c3.showSelfRefs, true);
    assert.equal(c3.showBacklinks, true);
    assert.equal(c3.showExpoundersAndWitnesses, true);
    assert.equal(c3.showTypos, false);
    assert.equal(c3.showWordDiff, false);

    const c4 = resolveReadingLensCapabilities(4, { kinyan: true, showDiscoursePivots: true });
    assert.equal(c4.showTypos, true);
    assert.equal(c4.showDiyukCheck, true);
    assert.equal(c4.showWordDiff, true);
    assert.equal(c4.showAuditSeal, true);
    assert.equal(c4.kinyan, true);
    assert.equal(c4.showDiscoursePivots, true);
  });

  it("maps legacy mode=pure/elucidated/kinyan and ?lens=0..4 bidirectionally", () => {
    assert.deepEqual(mapLegacyStudyModeToLens("pure"), {
      lens: 0,
      lensId: "daf_naki",
      kinyan: false,
      legacyMode: "pure",
    });
    assert.deepEqual(mapLegacyStudyModeToLens("elucidated"), {
      lens: 3,
      lensId: "beit_midrash",
      kinyan: false,
      legacyMode: "elucidated",
    });
    assert.deepEqual(mapLegacyStudyModeToLens("kinyan"), {
      lens: 3,
      lensId: "beit_midrash",
      kinyan: true,
      legacyMode: "kinyan",
    });

    // Orthogonal kinyan + explicit lens
    const p = parseReadingLensFromParams("?mode=kinyan&lens=2");
    assert.equal(p.lens, 2);
    assert.equal(p.lensId, "makor_tziyun");
    assert.equal(p.kinyan, true);

    // Named lens token
    assert.equal(parseReadingLensToken("critical"), 4);
    assert.equal(parseReadingLensToken("9"), null);
    assert.equal(parseReadingLensToken(-1), null);

    // Round-trip every (lens, kinyan) pair
    const levels: readonly ReadingLensLevel[] = [0, 1, 2, 3, 4];
    for (const lens of levels) {
      for (const kinyan of [false, true]) {
        const ser = serializeReadingLensToParams({ lens, kinyan });
        const params = new URLSearchParams();
        if (ser.modeParam !== "elucidated") params.set("mode", ser.modeParam);
        if (ser.lensParam !== null) params.set("lens", ser.lensParam);
        const back = parseReadingLensFromParams(params);
        assert.equal(back.lens, lens);
        assert.equal(back.kinyan, kinyan);
      }
    }
  });
});

describe("Consonant-locked Rabbinic discourse-pivot detector", () => {
  it("detects all 12 canonical discourse pivots in pointed and unpointed text without consonant mutation", () => {
    const samplePointed =
      'לְהָבִין עִנְיָן זֶה, הִנֵּה כְּתִיב בַּפָּסוּק, וְהִנֵּה אָמְנָם קָשֶׁה, אַךְ יֵשׁ לְהָבִין הַטַּעַם, אֲבָל בֶּאֱמֶת וְיֵשׁ לוֹמַר וְנִרְאֶה לוֹמַר כֵּן, וּבָזֶה יוּבָן וּלְפִי זֶה יוּבָן הֵיטֵב, וְהָעִנְיָן הוּא דְּעוֹד י״ל בָּזֶה.';
    const pivots = detectDiscoursePivots(samplePointed);
    const cuesFound = pivots.map((p) => p.canonicalCue);

    for (const spec of DISCOURSE_PIVOT_CUES) {
      assert.ok(
        cuesFound.includes(spec.canonicalCue),
        `Expected pivot cue ${spec.canonicalCue} in ${JSON.stringify(cuesFound)}`,
      );
    }

    // Strictly non-overlapping, in-bounds, and zero consonant/nikud drift when re-joined
    let cursor = 0;
    let reconstructed = "";
    for (const sp of pivots) {
      assert.ok(sp.start >= cursor, "Pivot spans must be non-overlapping and sorted");
      assert.ok(sp.end > sp.start && sp.end <= samplePointed.length);
      assert.equal(sp.matchedText, samplePointed.slice(sp.start, sp.end));
      // Next character after `sp.end` must NOT be a dangling combining vowel mark
      if (sp.end < samplePointed.length) {
        const nextCode = samplePointed.charCodeAt(sp.end);
        const isDanglingMark = nextCode >= 0x0591 && nextCode <= 0x05c7 && nextCode !== 0x05be;
        assert.equal(isDanglingMark, false, `Dangling nikud mark after ${sp.matchedText}`);
      }
      reconstructed += samplePointed.slice(cursor, sp.start) + sp.matchedText;
      cursor = sp.end;
    }
    reconstructed += samplePointed.slice(cursor);
    assert.equal(reconstructed, samplePointed);
    assert.equal(stripHebrewDiacritics(reconstructed), stripHebrewDiacritics(samplePointed));
  });

  it("prefers longest multi-word pivot ('אך יש להבין') over embedded shorter cue ('להבין')", () => {
    const spans = detectDiscoursePivots("אך יש להבין מדוע נאמר כן");
    assert.equal(spans.length, 1);
    assert.equal(spans[0]?.canonicalCue, "אך יש להבין");
  });
});

describe("Objective Lashon difficulty profiler & 2-tier apparatus partition", () => {
  it("profiles real corpus shard segments with bounded [0, 1] heat and valid time buckets", () => {
    const rawJson = fs.readFileSync("data/maamarim/vayeshev/vayeshev-5671-01.json", "utf8");
    const maamar = JSON.parse(rawJson) as Maamar;

    const prof = profileMaamarDifficulty(maamar);
    assert.equal(prof.maamarId, "vayeshev-5671-01");
    assert.ok(prof.wordCount > 100);
    assert.ok(prof.estMinutes >= 1);
    assert.ok(["5m", "15m", "30m+"].includes(prof.timeBucket));
    assert.ok(prof.overallHeat >= 0 && prof.overallHeat <= 1);
    assert.equal(prof.segmentHeats[0]?.heat, 0, "year_header has 0 heat");
    for (const sh of prof.segmentHeats) {
      assert.ok(sh.heat >= 0 && sh.heat <= 1);
      assert.ok(sh.rtDensity >= 0 && sh.rtDensity <= 1);
      assert.ok(sh.aramaicDensity >= 0 && sh.aramaicDensity <= 1);
    }

    // Partition apparatus at lens 1 (Biur only) vs lens 3 (Beit Midrash)
    const biurOnly = partitionMaamarApparatus(maamar, resolveReadingLensCapabilities(1));
    assert.ok((biurOnly[1]?.biur.subheadings.length ?? 0) >= 1);
    assert.equal(biurOnly[1]?.tziyun.citations.length, 0);

    const fullDesk = partitionMaamarApparatus(maamar, resolveReadingLensCapabilities(3));
    assert.ok((fullDesk[1]?.tziyun.citations.length ?? 0) >= 1);
  });

  it("scores Aramaic/Kabbalah/RT-dense segments strictly hotter than plain Hebrew prose", () => {
    const plainSeg: Segment = {
      seg_index: 1,
      discourse_role: "development",
      source_raw: "ומשה עלה אל האלהים ויקרא אליו מן ההר לאמר כה תאמר לבית יעקב ותגיד לבני ישראל",
    };
    const denseSeg: Segment = {
      seg_index: 2,
      discourse_role: "development",
      source_raw:
        'ודאיתא בזוה"ק דאורייתא וקוב"ה כולא חד בבחי\' אצילות וספירות זעיר אנפין ונוקבא וצמצום האורות והכלים כמ"ש אאמו"ר זצוקלל"ה וקמ"ל דליכא פירודא בעלמא',
      rashei_tevos: [
        { char_start: 8, char_end: 14, abbr: 'בזוה"ק', expanded_he: "בזוהר הקדוש" },
        { char_start: 24, char_end: 30, abbr: 'וקוב"ה', expanded_he: "וקודשא בריך הוא" },
        { char_start: 40, char_end: 45, abbr: "בבחי'", expanded_he: "בבחינת" },
        { char_start: 101, char_end: 105, abbr: 'כמ"ש', expanded_he: "כמו שכתוב" },
        { char_start: 106, char_end: 112, abbr: 'אאמו"ר', expanded_he: "אדוני אבי מורי ורבי" },
      ],
    };

    const pPlain = profileSegmentDifficulty(plainSeg);
    const pDense = profileSegmentDifficulty(denseSeg);
    assert.ok(pDense.heat > pPlain.heat + 0.25);
    assert.ok(pDense.aramaicDensity > pPlain.aramaicDensity);
    assert.ok(pDense.kabbalahDensity > pPlain.kabbalahDensity);

    assert.equal(profileTocStatsTimeBucket({ segment_count: 2, word_count: 300, estimated_minutes: 5, citation_count: 2, parallel_count: 1 }).timeBucket, "5m");
    assert.equal(profileTocStatsTimeBucket({ segment_count: 5, word_count: 1400, estimated_minutes: 14, citation_count: 10, parallel_count: 3 }).timeBucket, "15m");
    assert.equal(profileTocStatsTimeBucket({ segment_count: 12, word_count: 3500, estimated_minutes: 32, citation_count: 25, parallel_count: 8 }).timeBucket, "30m+");
  });
});

describe("Deterministic Note-to-Note pointer deduplicator", () => {
  it("links repeated sefaria_ref, motif_id, and angle_id citations to the earliest note with gematria", () => {
    const cits: readonly Citation[] = [
      {
        citation_id: "cit-1",
        seg_index: 2,
        sefaria_ref: "Genesis 2:1",
        motif_id: "motif-shabbos-soul",
        angle_id: "ang-1",
      },
      {
        citation_id: "cit-2",
        seg_index: 2,
        sefaria_ref: "Shabbat 21b:4",
        angle_id: "ang-chanukah",
      },
      {
        citation_id: "cit-3",
        seg_index: 3,
        sefaria_ref: "Genesis 2:1",
        motif_id: "motif-shabbos-soul",
      },
      {
        citation_id: "cit-4",
        seg_index: 3,
        sefaria_ref: "Zohar 2:14a",
        motif_id: "motif-shabbos-soul",
      },
      {
        citation_id: "cit-5",
        seg_index: 4,
        sefaria_ref: "Maharal, Ner Mitzvah 1",
        angle_id: "ang-chanukah",
      },
    ];

    const pointers = buildNoteToNotePointers(cits);
    assert.equal(pointers.has("cit-1"), false);
    assert.equal(pointers.has("cit-2"), false);

    // cit-3 matches cit-1 by exact sefaria_ref (highest precedence)
    const p3 = pointers.get("cit-3");
    assert.ok(p3);
    assert.equal(p3.targetCitationId, "cit-1");
    assert.equal(p3.targetFootnoteNum, 1);
    assert.equal(p3.matchReason, "sefaria_ref");
    assert.equal(p3.pointerTextHe, "וראה לעיל הערה א׳");

    // cit-4 has a distinct sefaria_ref, so it matches cit-1 by motif_id
    const p4 = pointers.get("cit-4");
    assert.ok(p4);
    assert.equal(p4.targetCitationId, "cit-1");
    assert.equal(p4.matchReason, "motif_id");

    // cit-5 matches cit-2 by shared interpretive angle_id
    const p5 = pointers.get("cit-5");
    assert.ok(p5);
    assert.equal(p5.targetCitationId, "cit-2");
    assert.equal(p5.targetFootnoteNum, 2);
    assert.equal(p5.matchReason, "angle_id");
    assert.equal(p5.pointerTextHe, "וראה לעיל הערה ב׳");
  });
});
