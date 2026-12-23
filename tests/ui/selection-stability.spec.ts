import { RICH_MAAMAR_ID, loadMaamar } from "./corpus.ts";
import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";

const richMaamar = loadMaamar(RICH_MAAMAR_ID);

test.describe("Makor Selection Survival Invariant", () => {
  test("preserves Range Text nodes and live selection inside p.makor-passage across hover, bookmark, theme, and drawer transitions", async ({
    page,
  }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const firstPassage = page
      .locator('#sefer-sheet .segment-block[data-seg="2"] p.makor-passage')
      .first();
    await expect(firstPassage).toBeVisible();

    const selectedInfo = assertDefined(
      await firstPassage.evaluate((pEl) => {
        const walker = document.createTreeWalker(pEl, NodeFilter.SHOW_TEXT);
        let chosen: Node | null = null;
        let node = walker.nextNode();
        while (node !== null) {
          if (
            node.parentElement?.closest(
              ".cit-sup, .rt-inline-exp, .typo-inline-corr, [aria-hidden='true']",
            )
          ) {
            node = walker.nextNode();
            continue;
          }
          const txt = node.nodeValue || "";
          if (txt.trim().length >= 8) {
            chosen = node;
            break;
          }
          node = walker.nextNode();
        }
        if (!chosen) return null;

        const txt = chosen.nodeValue || "";
        const startOffset = txt.search(/\S/);
        const endOffset = Math.min(txt.length, startOffset + 6);
        const range = document.createRange();
        range.setStart(chosen, startOffset);
        range.setEnd(chosen, endOffset);

        const sel = window.getSelection();
        if (!sel) return null;
        sel.removeAllRanges();
        sel.addRange(range);

        const selectedText = sel.toString();
        window.__makorSelAnchor = {
          startNode: chosen,
          endNode: chosen,
          startOffset,
          endOffset,
          selectedText,
        };
        return { selectedText };
      }),
      "selectedInfo",
    );

    expect(selectedInfo.selectedText.length).toBeGreaterThanOrEqual(4);

    const assertSelectionIntact = async (stepLabel: string): Promise<void> => {
      const check = await page.evaluate(() => {
        const anchor = window.__makorSelAnchor;
        const sel = window.getSelection();
        if (!anchor || !sel || sel.rangeCount === 0) {
          return {
            ok: false,
            reason: "Selection missing or collapsed",
            startConnected: Boolean(anchor?.startNode.isConnected),
          };
        }
        const r = sel.getRangeAt(0);
        return {
          ok:
            anchor.startNode.isConnected &&
            r.startContainer === anchor.startNode &&
            r.endContainer === anchor.endNode &&
            r.startOffset === anchor.startOffset &&
            r.endOffset === anchor.endOffset &&
            sel.toString() === anchor.selectedText,
          startConnected: anchor.startNode.isConnected,
          sameStartNode: r.startContainer === anchor.startNode,
          sameEndNode: r.endContainer === anchor.endNode,
          sameText: sel.toString() === anchor.selectedText,
          actualText: sel.toString(),
          expectedText: anchor.selectedText,
        };
      });
      expect(check, `Selection broke after: ${stepLabel}`).toMatchObject({
        ok: true,
        startConnected: true,
        sameStartNode: true,
        sameEndNode: true,
        sameText: true,
      });
    };

    // 1. Hover an inline annotation (rashei tevos / term gloss) & move away
    const inlineTrigger = page.locator("#sefer-sheet .rt-abbr, #sefer-sheet .term-gloss").first();
    await expect(inlineTrigger).toBeVisible();
    await inlineTrigger.hover();
    await expect(page.locator("#rt-popover")).toBeVisible();
    await page.mouse.move(5, 5);
    await expect(page.locator("#rt-popover")).toBeHidden();
    await assertSelectionIntact("hover inline annotation");

    // 2. Toggle bookmark on Segment 2 (on & off) without altering selection
    const bookmarkBtn = page
      .locator('#sefer-sheet .segment-block[data-seg="2"] [data-bookmark-seg="2"]')
      .first();
    await bookmarkBtn.click();
    await expect(bookmarkBtn).toHaveAttribute("aria-pressed", "true");
    await assertSelectionIntact("bookmark segment");

    // 3. Cycle theme with T shortcut
    await page.keyboard.press("t");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "sepia");
    await assertSelectionIntact("toggle theme");

    // 4. Open Ayen Bifnim citation drawer with ']' and close with Escape
    await page.keyboard.press("]");
    const drawer = page.getByRole("dialog", { name: /עיין בפנים/ });
    await expect(drawer).toBeVisible();
    await assertSelectionIntact("open Ayen Bifnim drawer");

    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await assertSelectionIntact("close Ayen Bifnim drawer");
  });
});
