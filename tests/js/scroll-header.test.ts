import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { computeNextScrollHeaderHidden } from "../../web/src/utils/scrollHeader.ts";

describe("computeNextScrollHeaderHidden", () => {
  it("always shows header near the top of the page", () => {
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: 0,
        lastScrollY: 200,
        currentlyHidden: true,
        suppressHide: false,
      }),
      { hidden: false, nextLastScrollY: 0 },
    );
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: 80,
        lastScrollY: 40,
        currentlyHidden: true,
        suppressHide: false,
      }),
      { hidden: false, nextLastScrollY: 80 },
    );
  });

  it("hides header when scrolling down past threshold", () => {
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: 160,
        lastScrollY: 120,
        currentlyHidden: false,
        suppressHide: false,
      }),
      { hidden: true, nextLastScrollY: 160 },
    );
  });

  it("reveals header when scrolling up past show delta", () => {
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: 150,
        lastScrollY: 160,
        currentlyHidden: true,
        suppressHide: false,
      }),
      { hidden: false, nextLastScrollY: 150 },
    );
  });

  it("ignores micro-jitter below hysteresis deltas and keeps anchor", () => {
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: 164,
        lastScrollY: 160,
        currentlyHidden: false,
        suppressHide: false,
      }),
      { hidden: false, nextLastScrollY: 160 },
    );
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: 157,
        lastScrollY: 160,
        currentlyHidden: true,
        suppressHide: false,
      }),
      { hidden: true, nextLastScrollY: 160 },
    );
  });

  it("forces header visible while suppressHide is true", () => {
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: 500,
        lastScrollY: 300,
        currentlyHidden: true,
        suppressHide: true,
      }),
      { hidden: false, nextLastScrollY: 500 },
    );
  });

  it("accumulates micro-scrolls and clamps non-finite/negative values", () => {
    const step1 = computeNextScrollHeaderHidden({
      scrollY: 164,
      lastScrollY: 160,
      currentlyHidden: false,
      suppressHide: false,
    });
    assert.deepEqual(step1, { hidden: false, nextLastScrollY: 160 });
    const step2 = computeNextScrollHeaderHidden({
      scrollY: 169,
      lastScrollY: step1.nextLastScrollY,
      currentlyHidden: step1.hidden,
      suppressHide: false,
    });
    assert.deepEqual(step2, { hidden: true, nextLastScrollY: 169 });
    assert.deepEqual(
      computeNextScrollHeaderHidden({
        scrollY: Number.NaN,
        lastScrollY: -20,
        currentlyHidden: true,
        suppressHide: false,
      }),
      { hidden: false, nextLastScrollY: 0 },
    );
  });
});
