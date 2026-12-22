import { test, expect, waitForReaderReady } from "./fixtures.js";
import { FIRST_MAAMAR_ID, RICH_MAAMAR_ID, loadMaamar } from "./corpus.js";

const richMaamar = loadMaamar(RICH_MAAMAR_ID);
const crossYearMaamar = loadMaamar("chanukah-5672-01");

test.describe("UI Audit Regressions: Hebrew Parsha/Year Invariance, Study Table Toggle, Highlights & Pathways", () => {
  test("keeps Parsha/Moed names and Hebrew years in Hebrew in English UI mode, toggles Study Table pin state, and shows saved highlights in Study Hub", async ({
    page,
  }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    // Switch to English UI mode
    await page.keyboard.press("l");
    await expect(page.locator("html")).toHaveAttribute("data-ui-lang", "en");

    // Running folio header keeps both Parsha and year in Hebrew (zero 5670..5686 numeric years)
    const folio = page.locator(".running-folio-head");
    await expect(folio).toContainText("פרשת וישב");
    const folioText = await folio.innerText();
    expect(folioText).not.toMatch(/\b56[78]\d\b/);

    // Study Table pin button toggles reactively via aria-pressed
    const pinBtn = page.locator('[data-study-table-pin="1"]');
    await expect(pinBtn).toHaveAttribute("aria-pressed", "false");
    await pinBtn.click();
    await expect(pinBtn).toHaveAttribute("aria-pressed", "true");
    await expect(pinBtn).toContainText("On Study Table");

    // Seed a highlight via localStorage and open Study Hub -> Notes tab to verify highlight card rendering & removal
    await page.evaluate((mid) => {
      localStorage.setItem(
        "sm_highlights_v1",
        JSON.stringify({
          [`${mid}:2`]: [{ text: "יוסף הצדיק", createdAt: "2026-12-22T00:00:00.000Z" }],
        }),
      );
    }, FIRST_MAAMAR_ID);

    await page.locator("#btn-open-study").click();
    const notesTab = page.locator('[data-study-tab="notes"]');
    await expect(notesTab).toContainText("(1)");
    await notesTab.click();

    const hlCard = page.locator('[data-study-highlight-card="1"]');
    await expect(hlCard).toBeVisible();
    await expect(hlCard).toContainText("יוסף הצדיק");

    await hlCard.locator('[data-remove-study-highlight="1"]').click();
    await expect(hlCard).toHaveCount(0);
    await page.keyboard.press("Escape");

    // Unpin from Study Table
    await pinBtn.click();
    await expect(pinBtn).toHaveAttribute("aria-pressed", "false");
  });

  test("preserves Thematic Pathway navigation banner on clean /maamar/:id URLs and isolates cy-* cross-year focus slugs from #topic-search", async ({
    page,
  }) => {
    await page.goto("/themes");
    const firstStepLink = page.locator(".pathway-step").first();
    await expect(firstStepLink).toBeVisible();
    const stepHref = await firstStepLink.getAttribute("href");
    expect(stepHref).toMatch(/^\/maamar\/[a-z0-9-]+$/);

    await firstStepLink.click();
    const pathwayBanner = page.locator("[data-theme-pathway-banner]");
    await expect(pathwayBanner).toBeVisible();

    // Navigating via the cross-year badge on chanukah-5672-01 opens /topics/river?q=cy-... without leaking cy-* into #topic-search
    await page.goto("/maamar/chanukah-5672-01");
    await waitForReaderReady(page, crossYearMaamar.title.header_he);
    const cyBadge = page.locator('[data-cross-year-badge="1"]').first();
    await expect(cyBadge).toBeVisible();
    await cyBadge.click();
    await expect(page.locator("#topic-search")).toHaveValue("");
    await expect(page.locator("[data-focused-cross-year-banner]")).toBeVisible();
  });
});
