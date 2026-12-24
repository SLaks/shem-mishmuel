import assert from "node:assert/strict";
import test from "node:test";
import {
  compute3ConsChecksum,
  extractHebrewConsonants,
  isMoveVeiledInKinyan,
  resolveWordSpanInText,
  type BlueprintMoveSpec,
} from "../../web/src/reader/blueprintDomMapper.ts";
import {
  getBlueprintUiSnapshot,
  parseBlueprintDeepLinkHash,
  resetBlueprintUiState,
  setActiveBlueprintStep,
  setHoveredBlueprintStep,
  toggleBlueprintSpineSkim,
} from "../../web/src/reader/blueprintStore.ts";

test("extractHebrewConsonants and compute3ConsChecksum match Python nikud/maqaf invariance", () => {
  assert.equal(extractHebrewConsonants('וְאוּלָם נִרְאֶה־לוֹמַר:'), "ואולםנראהלומר");
  assert.equal(
    compute3ConsChecksum(['”וְהִנֵּה', "קָשֶׁה", "מְאֹד"]),
    "והנ",
  );
  assert.equal(
    compute3ConsChecksum(["והנה", "קשה", "מאד"]),
    "והנ",
  );
});

test("resolveWordSpanInText maps word indices across pointed/punctuated text and snaps +-2 drift via 3-consonant checksum", () => {
  const raw =
    "להבין ענין חנוכה הנה בגמרא מאי חנוכה. ואולם נראה לומר דאור החנוכה הוא אור הגנוז בתורה.";
  const pointedWithExtraSplit =
    "לְהָבִין עִנְיַן חֲנֻכָּה — הִנֵּה בַּגְּמָרָא מַאי חֲנֻכָּה. וְאוּלָם נִרְאֶה לוֹמַר דְּאוֹר הַחֲנֻכָּה הוּא אוֹר הַגָּנוּז בַּתּוֹרָה.";

  // In raw: "ואולם" is word index 7 (0..6 precede it). In pointedWithExtraSplit: standalone "—" shifts "ואולם" to index 8!
  const spec = {
    word_range: [7, 13] as const,
    checksum_3cons: "ואו",
  };
  const hitRaw = resolveWordSpanInText(raw, spec);
  assert.ok(hitRaw);
  assert.equal(hitRaw.checksumMatched, true);
  assert.ok(hitRaw.textSlice.startsWith("ואולם נראה לומר"));

  const hitShifted = resolveWordSpanInText(pointedWithExtraSplit, spec);
  assert.ok(hitShifted);
  assert.equal(hitShifted.checksumMatched, true);
  assert.equal(hitShifted.startWordIdx, 8);
  assert.ok(hitShifted.textSlice.startsWith("וְאוּלָם נִרְאֶה לוֹמַר"));
});

test("isMoveVeiledInKinyan veils unrevealed yesod and tirutz sub-moves while leaving kushya visible", () => {
  const kushyaMove: Pick<BlueprintMoveSpec, "stage" | "seg_index"> = {
    stage: "kushya",
    seg_index: 2,
  };
  const yesodMove: Pick<BlueprintMoveSpec, "stage" | "seg_index"> = {
    stage: "yesod",
    seg_index: 3,
  };
  const revealedNone = new Set<string>();
  const revealedSeg3 = new Set<string>(["seg-3"]);

  assert.equal(isMoveVeiledInKinyan(kushyaMove, true, revealedNone), false);
  assert.equal(isMoveVeiledInKinyan(yesodMove, true, revealedNone), true);
  assert.equal(isMoveVeiledInKinyan(yesodMove, true, revealedSeg3), false);
  assert.equal(isMoveVeiledInKinyan(yesodMove, false, revealedNone), false);
});

test("parseBlueprintDeepLinkHash and blueprintStore manage #p2-m2 deep links and Spine Skim cleanly", () => {
  assert.deepEqual(parseBlueprintDeepLinkHash("#p2-m3"), {
    stepId: "p2-m3",
    segIndex: 2,
    moveIndex: 3,
  });
  assert.deepEqual(parseBlueprintDeepLinkHash("p12-m1"), {
    stepId: "p12-m1",
    segIndex: 12,
    moveIndex: 1,
  });
  assert.equal(parseBlueprintDeepLinkHash("#seg-2"), null);
  assert.equal(parseBlueprintDeepLinkHash("#p0-m1"), null);

  resetBlueprintUiState();
  setActiveBlueprintStep("p2-m1");
  setHoveredBlueprintStep("p2-m2");
  toggleBlueprintSpineSkim(true);
  assert.deepEqual(getBlueprintUiSnapshot(), {
    activeStepId: "p2-m1",
    hoveredStepId: "p2-m2",
    spineSkimActive: true,
  });
  resetBlueprintUiState();
  assert.deepEqual(getBlueprintUiSnapshot(), {
    activeStepId: null,
    hoveredStepId: null,
    spineSkimActive: false,
  });
});
