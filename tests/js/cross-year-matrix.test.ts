import assert from "node:assert/strict";
import fs from "node:fs";
import { describe, it } from "node:test";

import {
  bucketGroupRowsByEra,
  buildCrossYearMatrixFromMaamarim,
  compileCrossYearMatrix,
  computeRtlYearPositionPct,
  detectCalendarBridgePair,
  diffGroupCitationAnchors,
  filterCrossYearGroups,
  getCrossYearSiblingsForMaamar,
  inferHistoricalEra,
} from "../../web/src/lib/crossYearMatrix.ts";
import type { Maamar } from "../../web/src/types/corpus.ts";

describe("Cross-Year Comparative Matrix & Chronological River Engine", () => {
  it("buckets Hebrew years 5670..5686 into the 3 RTL historical era bands with monotonic RTL coordinates", () => {
    assert.equal(inferHistoricalEra(5670), "pre_wwi_sochatchov");
    assert.equal(inferHistoricalEra(5674), "pre_wwi_sochatchov");
    assert.equal(inferHistoricalEra(5675), "wwi_refugee_lodz");
    assert.equal(inferHistoricalEra(5678), "wwi_refugee_lodz");
    assert.equal(inferHistoricalEra(5679), "post_wwi_poland_otwock");
    assert.equal(inferHistoricalEra(5686), "post_wwi_poland_otwock");

    assert.equal(computeRtlYearPositionPct(5670), 0);
    assert.equal(computeRtlYearPositionPct(5686), 100);
    assert.ok(computeRtlYearPositionPct(5676) > computeRtlYearPositionPct(5671));
    assert.ok(computeRtlYearPositionPct(5682) > computeRtlYearPositionPct(5676));
  });

  it("compiles cross_year_matrix.json, sorts rows chronologically, diffs shared vs unique anchors, and separates era bands", () => {
    const rawPayload = {
      schema_version: "2.0.0",
      generated_at: "2026-12-20T00:00:00Z",
      groups: [
        {
          group_id: "cy-ner-chanukah",
          title_he: "דין כבתה אין זקוק לה (שבת כ״א ע״ב)",
          anchor_ref: "Shabbat 21b:2",
          anchor_display_he: "שבת כ״א ע״ב",
          rows: [
            {
              maamar_id: "chanukah-5681-01",
              title_he: "חנוכה תרפ״א — עבודת התמדה באוטבוצק",
              section_id: "chanukah",
              year_num: 5681,
              year_he: "תרפ״א",
              opening_catalyst_he: "כבתה אין זקוק לה",
              opening_anchor_ref: "Shabbat 21b:2",
              kushya_he: "מדוע אין חיוב להדליק שוב?",
              core_yesod_he: "ההארה הפנימית מתקיימת גם אחר כביית האור החיצוני",
              avodah_he: "החזקת נקודת האור הפנימית",
              anchors: [
                { sefaria_ref: "Shabbat 21b:2", display_he: "שבת כ״א ע״ב" },
                { sefaria_ref: "Numbers 8:2", display_he: "במדבר ח׳:ב׳" },
                { sefaria_ref: "Zohar 2:14a", display_he: "זוהר ב׳ י״ד ע״א" },
              ],
            },
            {
              maamar_id: "vayeshev-5671-02",
              title_he: "וישב תרע״א — אור יוסף ונר חנוכה",
              section_id: "vayeshev",
              year_num: 5671,
              year_he: "תרע״א",
              opening_catalyst_he: "וישב יעקב",
              opening_anchor_ref: "Genesis 37:1",
              kushya_he: "מה הקשר בין פרשת וישב לחנוכה?",
              core_yesod_he: "אור שבעת ימי בראשית גנוז ביוסף ובנר חנוכה",
              avodah_he: "שמירת הפנימיות בגלות",
              anchors: [
                { sefaria_ref: "Shabbat 21b:2", display_he: "שבת כ״א ע״ב" },
                { sefaria_ref: "Genesis 37:1", display_he: "בראשית ל״ז:א׳" },
              ],
            },
            {
              maamar_id: "miketz-5676-01",
              title_he: "מקץ תרע״ו — נר חנוכה בימי מלחמה",
              section_id: "miketz",
              year_num: 5676,
              year_he: "תרע״ו",
              opening_catalyst_he: "ויהי מקץ שנתים ימים",
              opening_anchor_ref: "Genesis 41:1",
              kushya_he: "כיצד מתגלה האור בתוך החושך הכפול?",
              core_yesod_he: "בימי החורבן נדרשת התגברות מסירות נפש",
              avodah_he: "עמידה איתנה בחשכת הגלות",
              anchors: [
                { sefaria_ref: "Shabbat 21b:2", display_he: "שבת כ״א ע״ב" },
                { sefaria_ref: "Numbers 8:2", display_he: "במדבר ח׳:ב׳" },
                { sefaria_ref: "Genesis 41:1", display_he: "בראשית מ״א:א׳" },
              ],
            },
          ],
          evolution_edges: [
            {
              from_maamar_id: "vayeshev-5671-02",
              to_maamar_id: "miketz-5676-01",
              kind: "shifts_wartime_emphasis",
              verified: true,
              note_he: "מעבר מהארת סוכטשוב לחיזוק בימי המלחמה בלודז׳",
            },
            {
              from_maamar_id: "chanukah-5681-01",
              to_maamar_id: "vayeshev-5671-02",
              kind: "explicit_self_ref",
              verified: true,
            },
          ],
        },
      ],
    };

    const compiled = compileCrossYearMatrix(rawPayload);
    assert.equal(compiled.groups.length, 1);

    const grp = compiled.groups[0];
    assert.ok(grp);
    // Strictly sorted chronologically 5671 -> 5676 -> 5681
    assert.deepEqual(
      grp.rows.map((r) => r.yearNum),
      [5671, 5676, 5681],
    );
    assert.equal(grp.yearMin, 5671);
    assert.equal(grp.yearMax, 5681);
    assert.equal(grp.yearSpan, 10);
    assert.deepEqual(grp.erasSpanned, [
      "pre_wwi_sochatchov",
      "wwi_refugee_lodz",
      "post_wwi_poland_otwock",
    ]);

    // Calendar bridge auto-detected across Vayeshev <-> Miketz <-> Chanukah
    assert.equal(grp.isCalendarBridge, true);
    assert.equal(grp.calendarBridgeFamilyId, "kislev_tevet_chanukah");

    // Shared vs unique anchor diffing
    assert.deepEqual(grp.universalAnchorRefs, ["Shabbat 21b:2"]);
    assert.deepEqual(
      grp.sharedAnchors.map((a) => a.sefariaRef),
      ["Shabbat 21b:2", "Numbers 8:2"],
    );
    assert.deepEqual(
      grp.uniqueAnchorsByMaamar["vayeshev-5671-02"]?.map((a) => a.sefariaRef),
      ["Genesis 37:1"],
    );
    assert.deepEqual(
      grp.uniqueAnchorsByMaamar["miketz-5676-01"]?.map((a) => a.sefariaRef),
      ["Genesis 41:1"],
    );
    assert.deepEqual(
      grp.uniqueAnchorsByMaamar["chanukah-5681-01"]?.map((a) => a.sefariaRef),
      ["Zohar 2:14a"],
    );

    // Stroke style: solid_gold for explicit_self_ref, solid_ink for blind-verified wartime shift
    const selfRefEdge = grp.evolutionEdges.find((e) => e.kind === "explicit_self_ref");
    const wartimeEdge = grp.evolutionEdges.find((e) => e.kind === "shifts_wartime_emphasis");
    assert.equal(selfRefEdge?.strokeStyle, "solid_gold");
    assert.equal(wartimeEdge?.strokeStyle, "solid_ink");

    // Era bucketing for RTL River
    const buckets = bucketGroupRowsByEra(grp);
    assert.equal(buckets.length, 3);
    const [b0, b1, b2] = buckets;
    assert.ok(b0 && b1 && b2);
    assert.equal(b0.era, "pre_wwi_sochatchov");
    assert.equal(b0.rows.length, 1);
    assert.equal(b1.era, "wwi_refugee_lodz");
    assert.equal(b1.rows.length, 1);
    assert.equal(b2.era, "post_wwi_poland_otwock");
    assert.equal(b2.rows.length, 1);

    // Siblings lookup for SeferReader badge (`עוד שנים על מקור זה (N)`)
    const siblings = getCrossYearSiblingsForMaamar(compiled, "vayeshev-5671-02");
    assert.equal(siblings.totalSiblingCount, 2);
    assert.equal(siblings.primaryGroupId, "cy-ner-chanukah");
    assert.deepEqual(
      siblings.siblings.map((s) => s.maamarId),
      ["miketz-5676-01", "chanukah-5681-01"],
    );
    // Explicitly prioritizes solid_gold self_ref link to 5681
    const sib5681 = siblings.siblings.find((s) => s.maamarId === "chanukah-5681-01");
    assert.ok(sib5681);
    assert.equal(sib5681.relationKind, "explicit_self_ref");
    assert.equal(sib5681.strokeStyle, "solid_gold");
  });

  it("filters calendar bridges across Vayeshev <-> Chanukah <-> Miketz <-> Vayigash and computes standalone anchor diffs", () => {
    assert.equal(detectCalendarBridgePair("vayeshev", "chanukah").isBridge, true);
    assert.equal(detectCalendarBridgePair("chanukah", "miketz").isBridge, true);
    assert.equal(detectCalendarBridgePair("miketz", "vayigash").isBridge, true);
    assert.equal(detectCalendarBridgePair("vayeshev", "vayigash").isBridge, true);
    assert.equal(detectCalendarBridgePair("vayeshev", "vayeshev").isBridge, false);
    assert.equal(detectCalendarBridgePair("vayeshev", "pesach").isBridge, false);

    const diff = diffGroupCitationAnchors([
      {
        maamarId: "m1",
        anchors: [
          { sefariaRef: "Genesis 37:1", displayHe: "בראשית ל״ז:א׳" },
          { sefariaRef: "Psalms 90:1", displayHe: "תהלים צ׳:א׳" },
        ],
      },
      {
        maamarId: "m2",
        anchors: [
          { sefariaRef: "Genesis 37:1", displayHe: "בראשית ל״ז:א׳" },
          { sefariaRef: "Shabbat 21b:2", displayHe: "שבת כ״א ע״ב" },
        ],
      },
    ]);
    assert.deepEqual(diff.universalAnchorRefs, ["Genesis 37:1"]);
    assert.deepEqual(
      diff.uniqueByMaamar["m1"]?.map((a) => a.sefariaRef),
      ["Psalms 90:1"],
    );
    assert.deepEqual(
      diff.uniqueByMaamar["m2"]?.map((a) => a.sefariaRef),
      ["Shabbat 21b:2"],
    );
  });

  it("builds a deterministic fallback matrix directly from loaded Maamar shards including real corpus shards", () => {
    const m1 = JSON.parse(
      fs.readFileSync("data/maamarim/vayeshev/vayeshev-5671-01.json", "utf8"),
    ) as Maamar;
    const m2: Maamar = {
      ...m1,
      maamar_id: "chanukah-5677-01",
      section_id: "chanukah",
      year: {
        hebrew: 'תרע"ז',
        numeric: 5677,
        historical_era: "wwi_refugee_lodz",
        era_label_he: "לודז׳ במלחמה",
      },
      title: {
        header_he: "אור השבת בנר חנוכה",
        dibur_hamatchil_he: "ויכלו השמים",
      },
      self_refs: [
        {
          self_ref_id: "sr-test-cross",
          seg_index: 1,
          target_maamar_id: m1.maamar_id,
          display_ref_he: "וישב תרע״א",
        },
      ],
    };

    const matrix = buildCrossYearMatrixFromMaamarim([m1, m2]);
    assert.ok(matrix.groups.length >= 1);

    const bridgeGroups = filterCrossYearGroups(matrix, {
      calendarBridgeOnly: true,
      era: "wwi_refugee_lodz",
      minYears: 2,
    });
    assert.ok(bridgeGroups.length >= 1);
    assert.ok(
      bridgeGroups.some((g) =>
        g.evolutionEdges.some((e) => e.kind === "explicit_self_ref" && e.strokeStyle === "solid_gold"),
      ),
    );
  });

  it("parses Python pipeline cross_year_matrix.json contract (rows[].unique_anchors, relation, provenance, shared_refs)", () => {
    const pipelinePayload = {
      schema_version: "2.0.0",
      generated_at: "2026-12-20T14:42:00Z",
      groups: [
        {
          group_id: "grp-shabbat-21b",
          title_he: "שבת כ״א ע״ב",
          basis: "opening_anchor",
          anchor_ref: "Shabbat 21b:2",
          anchor_display_he: "שבת כ״א ע״ב",
          section_ids: ["vayeshev", "chanukah"],
          year_span: [5671, 5676],
          is_calendar_bridge: true,
          rows: [
            {
              maamar_id: "vayeshev-5671-01",
              section_id: "vayeshev",
              section_title_he: "וישב",
              header_he: "וישב תרע״א",
              year_num: 5671,
              year_he: "תרע״א",
              historical_era: "pre_wwi_sochatchov",
              opening_catalyst_he: "ויכלו השמים",
              kushya_he: "מהו ענין יוסף ואחיו?",
              core_yesod_he: "שבת מאחדת את הפרטים",
              avodah_he: "הכנעה אל הכלל",
              shared_anchors: [{ sefaria_ref: "Shabbat 21b:2", display_he: "שבת כ״א ע״ב" }],
              unique_anchors: [{ sefaria_ref: "Genesis 37:1", display_he: "בראשית ל״ז:א׳" }],
              evolution_edges: [
                {
                  from_maamar_id: "vayeshev-5671-01",
                  to_maamar_id: "chanukah-5676-01",
                  relation: "shifts_wartime_emphasis",
                  provenance: "blind_verified",
                  shared_refs: ["Shabbat 21b:2"],
                  note_he: "מעבר מסוכטשוב לחיזוק בימי המלחמה",
                },
                {
                  from_maamar_id: "vayeshev-5671-01",
                  to_maamar_id: "chanukah-5676-01",
                  relation: "calendar_bridge",
                  provenance: "deterministic",
                  shared_refs: ["Shabbat 21b:2"],
                },
              ],
            },
            {
              maamar_id: "chanukah-5676-01",
              section_id: "chanukah",
              section_title_he: "חנוכה",
              header_he: "חנוכה תרע״ו",
              year_num: 5676,
              year_he: "תרע״ו",
              historical_era: "wwi_refugee_lodz",
              opening_catalyst_he: "כבתה אין זקוק לה",
              kushya_he: "מדוע אין זקוק להדליק שוב?",
              core_yesod_he: "אור פנימי קיים בחשכת המלחמה",
              avodah_he: "החזקת נקודת האור",
              shared_anchors: [{ sefaria_ref: "Shabbat 21b:2", display_he: "שבת כ״א ע״ב" }],
              unique_anchors: [{ sefaria_ref: "Zohar 2:14a", display_he: "זוהר ב׳ י״ד ע״א" }],
              evolution_edges: [
                {
                  from_maamar_id: "chanukah-5676-01",
                  to_maamar_id: "vayeshev-5671-01",
                  relation: "self_ref",
                  provenance: "explicit_self_ref",
                  shared_refs: ["Shabbat 21b:2"],
                },
              ],
            },
          ],
        },
      ],
    };

    const compiled = compileCrossYearMatrix(pipelinePayload);
    const grp = compiled.groups[0];
    assert.ok(grp);

    // unique_anchors preserved and diffed accurately per row
    assert.deepEqual(
      grp.uniqueAnchorsByMaamar["vayeshev-5671-01"]?.map((a) => a.sefariaRef),
      ["Genesis 37:1"],
    );
    assert.deepEqual(
      grp.uniqueAnchorsByMaamar["chanukah-5676-01"]?.map((a) => a.sefariaRef),
      ["Zohar 2:14a"],
    );
    assert.deepEqual(grp.universalAnchorRefs, ["Shabbat 21b:2"]);

    // relation + provenance + shared_refs preserved accurately
    const selfRef = grp.evolutionEdges.find((e) => e.kind === "explicit_self_ref");
    const wartime = grp.evolutionEdges.find((e) => e.kind === "shifts_wartime_emphasis");
    const bridge = grp.evolutionEdges.find((e) => e.kind === "calendar_bridge");
    assert.ok(selfRef && wartime && bridge);

    assert.equal(selfRef.verified, true);
    assert.equal(selfRef.strokeStyle, "solid_gold");
    assert.deepEqual(selfRef.sharedAnchors, ["Shabbat 21b:2"]);

    assert.equal(wartime.verified, true);
    assert.equal(wartime.strokeStyle, "solid_ink");
    assert.deepEqual(wartime.sharedAnchors, ["Shabbat 21b:2"]);

    assert.equal(bridge.verified, false);
    assert.equal(bridge.strokeStyle, "dashed_ink");
    assert.deepEqual(bridge.sharedAnchors, ["Shabbat 21b:2"]);
  });
});
