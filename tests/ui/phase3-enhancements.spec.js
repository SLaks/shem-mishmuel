// @ts-check
import { expect, test } from "@playwright/test";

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
    const firstPrimerBtn = musagSection.locator(".musag-card-toggle").first();
    await expect(firstPrimerBtn).toBeVisible();
    await firstPrimerBtn.click();
    await expect(musagSection.locator(".musag-card-details").first()).toBeVisible();

    await page.goto("/topics/lineage");
    await page.getByRole("link", { name: "מי ומי בשושלת" }).click();
    await expect(page).toHaveURL(/\/topics\/dynasty$/);
    const dynastySection = page.locator(".dynasty-lineage-section");
    await expect(dynastySection).toBeVisible();
    const kotzkBtn = dynastySection.locator(".dynasty-node-btn", { hasText: "קוצק" }).first();
    await expect(kotzkBtn).toBeVisible();
    await kotzkBtn.click();
    await expect(dynastySection.locator(".dynasty-inspector")).toContainText("קוצק");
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
    const addCurrentBtn = page.getByRole("button", { name: /הוסף מאמר נוכחי|Add current maamar/ });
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
