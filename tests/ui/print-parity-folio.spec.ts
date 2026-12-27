import { expect, test, waitForReaderReady } from "./fixtures.ts";

test.describe("Print-Parity Apparatus: Classic 3-Band Sefer Folio, Print Preset & 3-Axis Stances", () => {
  test("Classic 3-Band Sefer Folio toggle switches SeferReader layout cleanly in Hebrew and English modes", async ({
    page,
  }) => {
    await page.goto("/maamar/vayeshev-5671-01?lens=3");
    await waitForReaderReady(page);

    const folioBtn = page.getByRole("button", {
      name: /צורת הדף המבואר|Classic 3-Band Sefer Folio/,
    });
    await expect(folioBtn).toBeVisible();
    await expect(folioBtn).toHaveAttribute("aria-pressed", "false");

    const sheet = page.locator("#sefer-sheet");
    await expect(sheet).not.toHaveClass(/is-classic-folio/);

    await folioBtn.click();
    await expect(folioBtn).toHaveAttribute("aria-pressed", "true");
    await expect(sheet).toHaveClass(/is-classic-folio/);
    await expect(sheet).toHaveAttribute("data-classic-folio", "1");

    // Verify zero raw internal underscore tokens or ASCII arrows leak in rendered apparatus (HE & EN)
    await expect(sheet).not.toContainText("yesod_lineage");
    await expect(sheet).not.toContainText("polish_pshischa");
    await expect(sheet).not.toContainText("->");

    await page.keyboard.press("l");
    await expect(folioBtn).toContainText("Classic 3-Band Sefer Folio");
    await expect(sheet).not.toContainText("yesod_lineage");
    await expect(sheet).not.toContainText("->");
    await page.keyboard.press("l");

    // Toggling off restores normal single-flow layout
    await folioBtn.click();
    await expect(folioBtn).toHaveAttribute("aria-pressed", "false");
    await expect(sheet).not.toHaveClass(/is-classic-folio/);
  });

  test("Print Modal Classic 3-Band Folio preset toggles 2-column dual-band checkboxes and resets on 30m", async ({
    page,
  }) => {
    await page.goto("/maamar/vayeshev-5671-01");
    await waitForReaderReady(page);

    await page.getByRole("button", { name: /הדפס דף לימוד|Print/i }).first().click();
    const printModal = page.getByRole("dialog", {
      name: /אפשרויות הדפסת דף לימוד|Print/i,
    });
    await expect(printModal).toBeVisible();

    const twoColBox = printModal.locator("#popt-twocol");
    const dualBandBox = printModal.locator("#popt-dualband");
    await expect(twoColBox).not.toBeChecked();

    const folioPresetBtn = printModal.getByRole("button", {
      name: /צורת הדף המבואר|Classic 3-Band Folio/,
    });
    await expect(folioPresetBtn).toBeVisible();
    await folioPresetBtn.click();
    await expect(folioPresetBtn).toHaveAttribute("aria-pressed", "true");
    await expect(twoColBox).toBeChecked();
    await expect(dualBandBox).toBeChecked();

    // Switching back to 30m resets twoColumn back to unchecked
    const preset30m = printModal.locator("button[data-print-preset='30m']");
    await preset30m.click();
    await expect(preset30m).toHaveAttribute("aria-pressed", "true");
    await expect(twoColBox).not.toBeChecked();
    await expect(dualBandBox).toBeChecked();
  });
});
