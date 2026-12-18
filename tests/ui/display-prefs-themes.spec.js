import { test, expect, waitForReaderReady } from "./fixtures.js";
import { FIRST_MAAMAR_ID, loadMaamar } from "./corpus.js";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);

test.describe("Themes, Display Preferences, Font Scaling & Focus Mode", () => {
  test("cycles Light -> Sepia -> Dark -> Light via toolbar and T shortcut with computed color and reload persistence", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const metaTheme = page.locator('meta[name="theme-color"]');
    const prefsBtn = page.getByRole("button", {
      name: "הגדרות תצוגה, גופן, ר״ת ושוליים",
    });
    const themeBtn = page.getByRole("button", { name: "החלף ערכת צבעים (T)" });
    const getBodyBg = () =>
      page.evaluate(() => getComputedStyle(document.body).backgroundColor);

    await expect(metaTheme).toHaveAttribute("content", "#F7F4EE");
    const lightBg = await getBodyBg();

    // Open Display Prefs and click -> Sepia
    await prefsBtn.click();
    await themeBtn.click();
    await expect(metaTheme).toHaveAttribute("content", "#F1E7D4");
    const sepiaBg = await getBodyBg();
    expect(sepiaBg).not.toBe(lightBg);

    // Reload preserves Sepia
    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(metaTheme).toHaveAttribute("content", "#F1E7D4");
    expect(await getBodyBg()).toBe(sepiaBg);

    // T key -> Dark
    await page.keyboard.press("t");
    await expect(metaTheme).toHaveAttribute("content", "#141312");
    const darkBg = await getBodyBg();
    expect(darkBg).not.toBe(sepiaBg);
    expect(darkBg).not.toBe(lightBg);

    // T key -> Light
    await page.keyboard.press("t");
    await expect(metaTheme).toHaveAttribute("content", "#F7F4EE");
    expect(await getBodyBg()).toBe(lightBg);
  });

  test("display preferences popover controls theme, Makor font, density, inline abbreviations, and quiet markup with reload persistence", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const prefsBtn = page.getByRole("button", {
      name: "הגדרות תצוגה, גופן, ר״ת ושוליים",
    });
    const prefsDialog = page.getByRole("dialog", { name: /הגדרות תצוגה/ });
    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const passage = seg2.locator("p").first();

    // Open popover
    await expect(prefsBtn).toHaveAttribute("aria-expanded", "false");
    await prefsBtn.click();
    await expect(prefsBtn).toHaveAttribute("aria-expanded", "true");
    await expect(prefsDialog).toBeVisible();

    // 1. Theme button inside popover
    const sepiaOpt = prefsDialog.getByRole("button", { name: "ספיה" });
    await sepiaOpt.click();
    await expect(sepiaOpt).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute(
      "content",
      "#F1E7D4"
    );

    // 2. Makor typeface buttons -> verify computed fontFamily
    const frankOpt = prefsDialog.getByRole("button", { name: "Frank Ruhl" });
    await frankOpt.click();
    await expect(frankOpt).toHaveAttribute("aria-pressed", "true");
    const frankFont = await passage.evaluate(
      (el) => getComputedStyle(el).fontFamily
    );
    expect(frankFont).toContain("Frank Ruhl Libre");

    // 3. Density buttons -> verify computed lineHeight ordering (compact < spacious)
    const compactOpt = prefsDialog.getByRole("button", { name: "צפוף" });
    await compactOpt.click();
    await expect(compactOpt).toHaveAttribute("aria-pressed", "true");
    const compactLh = await passage.evaluate((el) =>
      parseFloat(getComputedStyle(el).lineHeight)
    );

    const spaciousOpt = prefsDialog.getByRole("button", { name: "מרווח" });
    await spaciousOpt.click();
    await expect(spaciousOpt).toHaveAttribute("aria-pressed", "true");
    const spaciousLh = await passage.evaluate((el) =>
      parseFloat(getComputedStyle(el).lineHeight)
    );
    expect(spaciousLh).toBeGreaterThan(compactLh);

    // 4. Inline Rashei Tevos toggle
    const inlineExp = seg2.getByText("[וגומר]", { exact: true }).first();
    await expect(inlineExp).toBeHidden();
    const inlineCheckbox = prefsDialog.getByRole("checkbox", {
      name: "פתיחת ר״ת בגוף הטקסט",
    });
    await inlineCheckbox.check();
    await expect(inlineExp).toBeVisible();

    // 5. Quiet Markup toggle (suppresses resting ::after marks & highlights hover-only)
    const abbrSpan = seg2.getByText(/^כמ"ש/).first();
    const decoBefore = await abbrSpan.evaluate(
      (el) => getComputedStyle(el).textDecorationLine
    );
    expect(decoBefore).toBe("none");

    const quietCheckbox = prefsDialog.getByRole("checkbox", {
      name: /מצב דף חלק/,
    });
    await quietCheckbox.check();
    await expect(page.locator("html")).toHaveAttribute("data-quiet-markup", "true");

    // Close on Escape
    await page.keyboard.press("Escape");
    await expect(prefsDialog).toBeHidden();
    await expect(prefsBtn).toHaveAttribute("aria-expanded", "false");

    // Reload preserves all display preferences
    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(inlineExp).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-quiet-markup", "true");
    expect(
      await passage.evaluate((el) => getComputedStyle(el).fontFamily)
    ).toContain("Frank Ruhl Libre");

    await prefsBtn.click();
    await expect(
      prefsDialog.getByRole("button", { name: "Frank Ruhl" })
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      prefsDialog.getByRole("button", { name: "מרווח" })
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      prefsDialog.getByRole("checkbox", { name: "פתיחת ר״ת בגוף הטקסט" })
    ).toBeChecked();
    await expect(
      prefsDialog.getByRole("checkbox", { name: /מצב דף חלק/ })
    ).toBeChecked();

    // Outside click dismisses popover
    await page
      .getByRole("main")
      .getByRole("article")
      .getByRole("heading", { level: 2 })
      .click();
    await expect(prefsDialog).toBeHidden();
  });

  test("scales Makor font size with bounds and toggles Focus Mode cleanly", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const passage = page
      .getByRole("region", { name: "אות ב׳" })
      .locator("p")
      .first();
    const getFontSize = () =>
      passage.evaluate((el) => parseFloat(getComputedStyle(el).fontSize));

    const initialSize = await getFontSize();
    const prefsBtn = page.getByRole("button", {
      name: "הגדרות תצוגה, גופן, ר״ת ושוליים",
    });
    await prefsBtn.click();
    const incBtn = page.getByRole("button", { name: "הגדל גופן" });
    const decBtn = page.getByRole("button", { name: "הקטן גופן" });

    await incBtn.click();
    await incBtn.click();
    const largerSize = await getFontSize();
    expect(largerSize).toBeGreaterThan(initialSize);

    // Reload preserves font scale
    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    expect(await getFontSize()).toBeCloseTo(largerSize, 1);

    // Re-open prefs to clamp upper & lower bounds
    await prefsBtn.click();
    for (let i = 0; i < 8; i++) await incBtn.click();
    const maxClamped = await getFontSize();
    await incBtn.click();
    expect(await getFontSize()).toBeCloseTo(maxClamped, 1);

    // Clamp lower bound
    for (let i = 0; i < 15; i++) await decBtn.click();
    const minClamped = await getFontSize();
    expect(minClamped).toBeLessThan(initialSize);
    await decBtn.click();
    expect(await getFontSize()).toBeCloseTo(minClamped, 1);
    await page.keyboard.press("Escape");

    // Focus Mode hides ToC on desktop, persists across reload, and toggles back via F
    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    const focusBtn = page.getByRole("button", { name: /מיקוד/ });

    await expect(toc).toBeVisible();
    await expect(focusBtn).toHaveAttribute("aria-pressed", "false");

    await focusBtn.click();
    await expect(focusBtn).toHaveAttribute("aria-pressed", "true");
    await expect(toc).toBeHidden();

    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(focusBtn).toHaveAttribute("aria-pressed", "true");
    await expect(toc).toBeHidden();

    await page.keyboard.press("f");
    await expect(focusBtn).toHaveAttribute("aria-pressed", "false");
    await expect(toc).toBeVisible();
  });
});
