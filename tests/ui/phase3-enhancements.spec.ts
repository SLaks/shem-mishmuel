import { assertDefined, expect, test } from "./fixtures.ts";

test.describe("Phase 3: Biurei Musagim, Era Context Card, Dynastic Lineage, Chazarah & Study Table", () => {
  test("Era Context Card opens from maamar header pill with milestone & pre-1932 oral tradition", async ({
    page,
  }) => {
    await page.goto("/maamar/vayeshev-5671-01");
    await expect(page.locator(".maamar-display-title")).toBeVisible();

    const eraBtn = page.locator("button.era-chip-btn").first();
    await expect(eraBtn).toBeVisible();
    await eraBtn.click();

    const eraDialog = page.locator("#era-context-card");
    await expect(eraDialog).toBeVisible();
    await expect(eraDialog.locator(".era-milestone-banner")).toBeVisible();
    await expect(eraDialog.locator(".oral-tradition-slip").first()).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(eraDialog).toBeHidden();
  });

  test("Biurei Musagim primer browser and Dynastic Lineage Map work on /topics", async ({
    page,
  }) => {
    await page.goto("/topics/concepts");
    await page.getByRole("link", { name: "ביאורי מושגים" }).click();
    await expect(page).toHaveURL(/\/topics\/primers$/);
    const musagSection = page.locator(".musagim-browser-section");
    await expect(musagSection).toBeVisible();
    // Topics filter bar scrolls away naturally (not sticky)
    const filterBarPos = await musagSection
      .locator(".topics-filter-bar")
      .first()
      .evaluate((el) => getComputedStyle(el).position);
    expect(filterBarPos).not.toBe("sticky");
    const firstPrimerBtn = musagSection.locator(".musag-card-toggle").first();
    await expect(firstPrimerBtn).toBeVisible();
    // Collapsed primer toggle fills the entire enclosing card so hover covers the whole card
    const collapsedMetrics = await musagSection.locator(".musag-card").evaluateAll((cards) =>
      cards.slice(0, 8).map((card) => {
        const btn = card.querySelector(".musag-card-toggle");
        if (!btn) return null;
        const c = card.getBoundingClientRect();
        const b = btn.getBoundingClientRect();
        return {
          cw: c.width,
          ch: c.height,
          bw: b.width,
          bh: b.height,
          borderPx: Number.parseFloat(getComputedStyle(card).borderTopWidth) * 2,
        };
      }),
    );
    expect(collapsedMetrics.length).toBeGreaterThan(0);
    for (const rawMetric of collapsedMetrics) {
      const m = assertDefined(rawMetric, "collapsedMetric");
      const borderPx = m.borderPx;
      expect(Math.abs(m.bw - (m.cw - borderPx))).toBeLessThanOrEqual(2);
      expect(Math.abs(m.bh - (m.ch - borderPx))).toBeLessThanOrEqual(2);
    }
    await firstPrimerBtn.click();
    await expect(musagSection.locator(".musag-card-details").first()).toBeVisible();

    await page.goto("/topics/lineage");
    // Non-dynasty authors on /topics/lineage open AuthorWorkPopup with real corpus links
    const nonDynastyAuthor = page
      .locator("button.author-profile-link[data-author-popup='1']")
      .first();
    await expect(nonDynastyAuthor).toBeVisible();
    await nonDynastyAuthor.click();
    const authorPopup = page.locator("#author-work-popup");
    await expect(authorPopup).toBeVisible();
    await expect(
      authorPopup.locator(".dynasty-works-row, .dynasty-samples-row").first(),
    ).toBeVisible();
    expect(await authorPopup.innerText()).not.toContain("_");
    await page.keyboard.press("Escape");
    await expect(authorPopup).toBeHidden();

    await page.getByRole("link", { name: "מי ומי בשושלת" }).click();
    await expect(page).toHaveURL(/\/topics\/dynasty$/);
    const dynastySection = page.locator(".dynasty-lineage-section");
    await expect(dynastySection).toBeVisible();
    const kotzkBtn = dynastySection.locator(".dynasty-node-btn", { hasText: "קוצק" }).first();
    await expect(kotzkBtn).toBeVisible();
    await kotzkBtn.click();
    const dynastyDialog = page.locator("#dynasty-master-popup");
    await expect(dynastyDialog).toBeVisible();
    await expect(dynastyDialog).toContainText("קוצק");
    await page.keyboard.press("Escape");
    await expect(dynastyDialog).toBeHidden();

    // Clicking a matched master name in Reader opens the exact same DynastyMasterPopup
    // and stacking an EntitySnippetPopup from its sample discourse chips pops one level at a time
    await page.goto("/maamar/vayeshev-5680-01");
    await expect(page.locator(".maamar-display-title")).toBeVisible();
    const masterBtn = page.locator("button.master-name-link").first();
    await expect(masterBtn).toBeVisible();
    await masterBtn.click();
    await expect(dynastyDialog).toBeVisible();

    const sampleChip = dynastyDialog.locator(".dynasty-sample-links a").first();
    await expect(sampleChip).toBeVisible();
    await sampleChip.click();
    const nestedSnippet = page.locator("#entity-snippet-popup");
    await expect(nestedSnippet).toBeVisible();
    await expect(nestedSnippet.locator(".compass-popup-excerpt")).toBeVisible({ timeout: 15_000 });
    // Escape pops only the topmost snippet popup, keeping DynastyMasterPopup open
    await page.keyboard.press("Escape");
    await expect(nestedSnippet).toHaveCount(0);
    await expect(dynastyDialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dynastyDialog).toBeHidden();

    // Opening DynastyMasterPopup from inside a CitationSlip parallel card does NOT dismiss the slip
    await page.goto("/maamar/vayeshev-5680-01?parallel=par-vayeshev-5680-01-02");
    await expect(page.locator(".maamar-display-title")).toBeVisible();
    const slipDialog = page.locator('#citation-slip aside[role="dialog"]').first();
    await expect(slipDialog).toBeVisible();
    const slipMaster = slipDialog.locator("button.master-name-link").first();
    await expect(slipMaster).toBeVisible();
    await slipMaster.click();
    await expect(dynastyDialog).toBeVisible();
    await expect(slipDialog).toBeVisible();
    // Clicking the close button or pressing Escape keeps CitationSlip open
    await page.keyboard.press("Escape");
    await expect(dynastyDialog).toBeHidden();
    await expect(slipDialog).toBeVisible();
  });

  test("Study Table pinning and Quiet Chazarah review work in Study Hub", async ({ page }) => {
    await page.goto("/maamar/vayeshev-5671-01");
    await expect(page.locator(".maamar-display-title")).toBeVisible();

    // Pin current maamar to Study Table
    const pinBtn = page.getByRole("button", { name: /\+ לשולחן|\+ Study Table/ });
    await expect(pinBtn).toBeVisible();
    await pinBtn.click();

    // Open Study Hub
    await page.locator("#btn-open-study").click();
    const tableTab = page.getByRole("tab", { name: /שולחן לימוד|Study Table/ });
    await expect(tableTab).toBeVisible();
    await tableTab.click();
    await expect(page.locator(".study-table-card")).toHaveCount(1);

    // Switch to Quiet Chazarah tab, add current maamar, reveal & rate
    const chazarahTab = page.getByRole("tab", { name: /חזרה|Chazarah/ });
    await chazarahTab.click();
    const addCurrentBtn = page.getByRole("button", {
      name: /הוסף מאמר נוכחי|Add current maamar/,
    });
    await addCurrentBtn.click();

    const showAllBtn = page.getByRole("button", { name: /הצג הכל|Show all/ });
    await expect(showAllBtn).toBeVisible();
    await showAllBtn.click();

    const revealBtn = page.getByRole("button", { name: /הצג תשובה|Reveal Answer/ }).first();
    await expect(revealBtn).toBeVisible();
    await revealBtn.click();

    const rememberedBtn = page.getByRole("button", { name: /זכרתי|Remembered/ }).first();
    await expect(rememberedBtn).toBeVisible();
    await rememberedBtn.click();
    await expect(page.locator(".chazarah-answer-box")).toHaveCount(0);
  });
});
