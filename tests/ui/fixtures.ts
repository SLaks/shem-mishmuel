import type { Locator, Page } from "@playwright/test";
import { test as base, expect } from "@playwright/test";
import { HEBREW_COMBINING_MARK_CHAR_RE, stripNikud } from "../../web/hebrew-text.ts";

declare global {
  interface Window {
    __xss?: number;
    __printCount?: number;
    __makorSelAnchor?: {
      startNode: Node;
      endNode: Node;
      startOffset: number;
      endOffset: number;
      selectedText: string;
    };
  }
}

export interface SelectionRect {
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly height: number;
}

export const HAS_NIKUD_RE = HEBREW_COMBINING_MARK_CHAR_RE;
export { stripNikud };

export function assertDefined<T>(value: T | null | undefined, label = "value"): T {
  if (value === null || value === undefined) {
    throw new Error(`Expected ${label} to be defined`);
  }
  return value;
}

export const test = base.extend({
  page: async ({ page }, use) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err: Error) => {
      pageErrors.push(err.message || String(err));
    });

    await page.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (route) => route.abort());

    await use(page);
    expect(pageErrors, "Expected zero uncaught page errors").toEqual([]);
  },
});

export { expect };

export async function waitForReaderReady(
  page: Page,
  expectedTitlePart?: string,
): Promise<Locator> {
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

export async function selectSubstringInLocator(
  _page: Page,
  locator: Locator,
  substring: string,
): Promise<SelectionRect> {
  await locator.scrollIntoViewIfNeeded();
  const rect = await locator.evaluate((el: Element, text: string): SelectionRect | null => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let current = walker.nextNode();
    while (current !== null) {
      const textVal = current.nodeValue ?? "";
      const idx = textVal.indexOf(text);
      if (idx >= 0) {
        const range = document.createRange();
        range.setStart(current, idx);
        range.setEnd(current, idx + text.length);
        const sel = window.getSelection();
        if (sel) {
          sel.removeAllRanges();
          sel.addRange(range);
        }
        const r = range.getBoundingClientRect();
        const evtOpts: MouseEventInit = {
          bubbles: true,
          cancelable: true,
          clientX: r.left + r.width / 2,
          clientY: r.top + r.height / 2,
        };
        const targetEl = current.parentElement ?? el;
        targetEl.dispatchEvent(new MouseEvent("mouseup", evtOpts));
        return { left: r.left, top: r.top, width: r.width, height: r.height };
      }
      current = walker.nextNode();
    }
    return null;
  }, substring);

  if (!rect) {
    throw new Error(`Substring "${substring}" not found inside locator`);
  }
  return rect;
}

export async function swipeDownFromLocator(
  page: Page,
  locator: Locator,
  distancePx = 220,
): Promise<void> {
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
