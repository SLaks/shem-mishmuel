import { FIRST_MAAMAR_ID, RICH_MAAMAR_ID, loadMaamar } from "./corpus.ts";
import {
  expect,
  swipeDownFromLocator,
  test,
  waitForReaderReady,
} from "./fixtures.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);

test.describe("Responsive Mobile & Tablet Layout + Touch Gestures", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("mobile ToC drawer opens/closes, stays open across axis/search, works on /topics cold load, and restores focus", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const tocBtn = page.getByRole("button", { name: "תוכן העניינים" });
    const controlsBtn = page.getByRole("button", {
      name: "אפשרויות תצוגה, שפה ואימות",
    });
    const focusBtn = page.getByRole("button", { name: /מיקוד/ });

    await expect(tocBtn).toBeVisible();
    await expect(tocBtn).toHaveAttribute("aria-expanded", "false");
    await expect(controlsBtn).toBeVisible();
    await expect(controlsBtn).toHaveAttribute("aria-expanded", "false");
    await expect(focusBtn).toBeHidden();

    // Open mobile ToC
    await tocBtn.click();
    await expect(tocBtn).toHaveAttribute("aria-expanded", "true");
    const tocDialog = page.getByRole("dialog", { name: "תוכן העניינים" });
    await expect(tocDialog).toBeVisible();

    // Switching ToC axis & searching keeps mobile drawer open
    await tocDialog
      .getByRole("navigation", { name: "סידור תוכן העניינים" })
      .getByRole("link", { name: "לפי שנים" })
      .click();
    await expect(page).toHaveURL(/axis=year/);
    await expect(tocDialog).toBeVisible();

    const tocSearch = tocDialog.getByPlaceholder(/חיפוש בכותרת/);
    await tocSearch.fill("5680");
    await expect(tocDialog).toBeVisible();

    // Selecting a discourse navigates and closes mobile ToC
    await tocDialog
      .getByRole("link", { name: new RegExp(richMaamar.title.header_he) })
      .click();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(tocDialog).toBeHidden();
    await expect(tocBtn).toHaveAttribute("aria-expanded", "false");

    // Reopen and close with Escape -> restores focus to tocBtn
    await tocBtn.click();
    await expect(tocDialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(tocDialog).toBeHidden();
    await expect(tocBtn).toBeFocused();

    // Cold load directly on /topics allows opening mobile ToC and navigating to Reader
    await page.goto("/topics");
    await expect(
      page.getByRole("heading", {
        level: 2,
        name: "מפתח נושאים, מושגי החסידות ומפתח הקושיות",
      }),
    ).toBeVisible();
    await tocBtn.click();
    await expect(tocDialog).toBeVisible();
    await tocDialog.getByRole("button", { name: /פרשת וישב/ }).click();
    await tocDialog
      .locator(".toc-section-block")
      .first()
      .locator(".toc-year-toggle")
      .first()
      .click();
    await tocDialog
      .getByRole("link", { name: new RegExp(firstMaamar.title.header_he) })
      .click();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(tocDialog).toBeHidden();
  });

  test("mobile controls sheet toggles and touch swipe-down dismisses mobile citation bottom sheet", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const controlsBtn = page.getByRole("button", {
      name: "אפשרויות תצוגה, שפה ואימות",
    });
    const prefsBtn = page.getByRole("button", {
      name: "הגדרות תצוגה, גופן, ר״ת ושוליים",
    });
    const nikudBtn = page.getByRole("button", { name: "ניקוד" });
    await expect(prefsBtn).toBeHidden();
    await expect(nikudBtn).toBeHidden();

    await controlsBtn.click();
    await expect(controlsBtn).toHaveAttribute("aria-expanded", "true");
    await expect(prefsBtn).toBeVisible();
    await prefsBtn.click();
    await expect(nikudBtn).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(controlsBtn).toHaveAttribute("aria-expanded", "false");
    await expect(nikudBtn).toBeHidden();

    // Open citation slip on mobile bottom sheet & dismiss via touch swipe down
    await page
      .getByRole("region", { name: "אות ב׳" })
      .getByRole("link", { name: "1", exact: true })
      .click();
    const slip = page.getByRole("dialog", { name: /עיין בפנים: בראשית ב׳:א׳/ });
    await expect(slip).toBeVisible();
    await expect(page).toHaveURL(/footnote=1/);

    const slipDragHandle = slip.locator('[data-slip-header="1"]').first();
    await swipeDownFromLocator(page, slipDragHandle, 240);

    await expect(slip).toBeHidden({ timeout: 5000 });
    await expect(page).not.toHaveURL(/footnote=/);
  });
});

test.describe("Tablet Responsive Layout", () => {
  test.use({ viewport: { width: 820, height: 900 }, hasTouch: true });

  test("hides desktop Focus button and toggles mobile ToC drawer cleanly at tablet width", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const tocBtn = page.getByRole("button", { name: "תוכן העניינים" });
    const focusBtn = page.getByRole("button", { name: /מיקוד/ });

    await expect(focusBtn).toBeHidden();
    await expect(tocBtn).toBeVisible();

    await tocBtn.click();
    const tocDialog = page.getByRole("dialog", { name: "תוכן העניינים" });
    await expect(tocDialog).toBeVisible();

    await tocDialog.getByRole("button", { name: "סגור" }).click();
    await expect(tocDialog).toBeHidden();
  });
});
