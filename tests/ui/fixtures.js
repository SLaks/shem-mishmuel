import { test as base, expect } from "@playwright/test";

export const HAS_NIKUD_RE = /[\u0591-\u05C7]/;

export const test = base.extend({
  page: async ({ page }, use) => {
    const pageErrors = [];
    page.on("pageerror", (err) => {
      pageErrors.push(err?.message || String(err));
    });

    await page.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (route) =>
      route.abort()
    );

    await use(page);
    expect(pageErrors, "Expected zero uncaught page errors").toEqual([]);
  },
});

export { expect };

export async function waitForReaderReady(page, expectedTitlePart) {
  const heading = page
    .getByRole("main")
    .getByRole("article")
    .getByRole("heading", { level: 2 });
  await expect(heading).toBeVisible({ timeout: 15_000 });
  if (expectedTitlePart) {
    await expect(heading).toContainText(expectedTitlePart);
  }
  return heading;
}

export async function selectSubstringInLocator(page, locator, substring) {
  await locator.scrollIntoViewIfNeeded();
  const rect = await locator.evaluate((el, text) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const idx = node.nodeValue.indexOf(text);
      if (idx >= 0) {
        const range = document.createRange();
        range.setStart(node, idx);
        range.setEnd(node, idx + text.length);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        const r = range.getBoundingClientRect();
        const evtOpts = {
          bubbles: true,
          cancelable: true,
          clientX: r.left + r.width / 2,
          clientY: r.top + r.height / 2,
        };
        const targetEl = node.parentElement || el;
        targetEl.dispatchEvent(new MouseEvent("mouseup", evtOpts));
        return { left: r.left, top: r.top, width: r.width, height: r.height };
      }
    }
    return null;
  }, substring);

  if (!rect) {
    throw new Error(`Substring "${substring}" not found inside locator`);
  }
  return rect;
}

export async function swipeDownFromLocator(page, locator, distancePx = 220) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  if (!box) {
    throw new Error("Cannot swipe down: target locator has no bounding box");
  }
  const x = Math.round(box.x + box.width / 2);
  const startY = Math.round(box.y + Math.min(20, box.height / 2));
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x, y: startY, id: 1 }],
  });
  const steps = 8;
  for (let i = 1; i <= steps; i++) {
    const y = Math.round(startY + (distancePx * i) / steps);
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x, y, id: 1 }],
    });
  }
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [],
  });
  await cdp.detach();
}
