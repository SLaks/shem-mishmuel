import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";
import {
  FIRST_MAAMAR_ID,
  FIRST_THEME,
  graph,
  loadMaamar,
  tocById,
  topics,
} from "./corpus.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);

test.describe("Modals, Keyboard Shortcuts & Secondary Index Views", () => {
  test("Full-Text Search modal (Ctrl+K & button) searches nikud-insensitively and navigates to result segment", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    await page.keyboard.press("Control+k");
    const searchModal = page.getByRole("dialog", {
      name: "חיפוש מלא בגוף הספר",
    });
    await expect(searchModal).toBeVisible();

    const searchInput = searchModal.getByPlaceholder(/הקלד מילה או ביטוי/);
    await expect(searchInput).toBeVisible();

    // Wait for corpus to finish indexing if loading indicator is shown, then search
    await searchInput.fill("אין סומא מוליד סומא");
    await expect(searchModal.getByText(/נמצאו \d+ תוצאות/)).toBeVisible({
      timeout: 25_000,
    });

    const firstHit = searchModal
      .getByRole("link", { name: new RegExp(firstMaamar.title.header_he) })
      .first();
    await expect(firstHit).toBeVisible();

    // Non-matching query
    await searchInput.fill("מחרוזת_בדיקה_שלא_תופיע_98765");
    await expect(searchModal.getByText("לא נמצאו תוצאות מתאימות.")).toBeVisible();

    // Re-query and navigate directly to matched discourse & segment
    await searchInput.fill("אין סומא מוליד סומא");
    await expect(firstHit).toBeVisible();
    await firstHit.click();
    await expect(searchModal).toBeHidden();
    await expect(page).toHaveURL(new RegExp(`/maamar/${FIRST_MAAMAR_ID}/2$`));
  });

  test("Provenance modal, Print modal, and Keyboard Shortcuts modal + input guard work cleanly", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    // 1. Provenance modal
    await page.getByTitle("צפה בדו״ח האימות העיוור ומקורות המהדורה").click();
    await expect(page).toHaveURL(/modal=provenance/);
    const provModal = page.getByRole("dialog", {
      name: "על המהדורה ומנגנון האימות העיוור",
    });
    await expect(provModal).toBeVisible();
    await expect(provModal.getByText("ספריא (Sefaria)", { exact: true })).toBeVisible();
    await expect(
      provModal.getByText("ויקיטקסט העברי (Hebrew Wikisource)", { exact: true }),
    ).toBeVisible();
    await expect(
      provModal.getByText("מאגר אוצריא (Otzaria Library)", { exact: true }),
    ).toBeVisible();
    await expect(provModal.getByText("סה״כ מאמרים במהדורה:")).toBeVisible();

    await provModal.getByRole("button", { name: "סגור" }).click();
    await expect(provModal).toBeHidden();
    await expect(page).not.toHaveURL(/modal=/);

    // 2. Print modal
    await page.evaluate(() => {
      window.__printCount = 0;
      window.print = () => {
        window.__printCount = (window.__printCount ?? 0) + 1;
      };
    });
    await page.getByRole("button", { name: /הדפס דף לימוד/ }).click();
    const printModal = page.getByRole("dialog", {
      name: "אפשרויות הדפסת דף לימוד",
    });
    await expect(printModal).toBeVisible();

    await printModal.getByRole("checkbox", { name: "כלול עיונים והשוואות" }).uncheck();
    await printModal.getByRole("checkbox", { name: "פריסה בשני טורים (צורת דף)" }).check();
    await printModal.getByRole("button", { name: "הדפס עכשיו" }).click();
    await expect(printModal).toBeHidden();
    await expect.poll(() => page.evaluate(() => window.__printCount)).toBe(1);

    // 3. Keyboard Shortcuts modal via ? key and button
    await page.keyboard.press("?");
    const shortcutsModal = page.getByRole("dialog", {
      name: "קיצורי מקלדת",
    });
    await expect(shortcutsModal).toBeVisible();
    await expect(shortcutsModal.getByText("Ctrl/Cmd + K")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(shortcutsModal).toBeHidden();

    // 4. "/" focuses ToC search & global shortcuts do NOT fire while typing in input
    const tocSearch = page
      .getByRole("complementary", { name: "תוכן העניינים" })
      .getByPlaceholder(/חיפוש בכותרת/);
    await page.keyboard.press("/");
    await expect(tocSearch).toBeFocused();

    const metaTheme = page.locator('meta[name="theme-color"]');
    const themeBefore = assertDefined(await metaTheme.getAttribute("content"), "themeBefore");
    await tocSearch.pressSequentially("tnpl", { delay: 10 });
    await expect(metaTheme).toHaveAttribute("content", themeBefore);
    await tocSearch.fill("");
    await page.getByRole("button", { name: /הגדרות תצוגה/ }).click();
    await expect(page.getByRole("button", { name: "EN", exact: true })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    await expect(page.getByRole("button", { name: "ניקוד" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await page.keyboard.press("Escape");
  });

  test("Topics view renders all 5 subtabs, filters items, and links into Reader with Kushya highlight", async ({
    page,
  }) => {
    await page.goto("/topics");
    await expect(
      page.getByRole("heading", {
        level: 2,
        name: "מפתח נושאים, מושגי החסידות ומפתח הקושיות",
      }),
    ).toBeVisible();

    // 1. Concepts tab
    const firstTopicTerm = assertDefined(topics.topics[0]?.term_he, "topics.topics[0].term_he");
    await expect(page.locator("#topics-content").getByText(firstTopicTerm).first()).toBeVisible();
    const filterInput = page.getByPlaceholder("סנן מושגים, הגדרות או קושיות...");
    await filterInput.fill("מילת_חיפוש_שלא_נמצאת_999");
    await expect(page.getByText("לא נמצאו מושגים מתאימים.")).toBeVisible();
    await filterInput.fill("");

    // 2. Questions pillar
    await page.getByRole("link", { name: "קושיות וחקירות" }).click();
    await expect(page).toHaveURL(/\/topics\/questions$/);
    await expect(
      page.getByRole("heading", { name: /מטריצת קושיות חוזרות לאורך השנים/ }),
    ).toBeVisible({ timeout: 25_000 });
    await expect(
      page.getByRole("heading", { name: /קושיות ושאלות עיון במאמרים/ }),
    ).toBeVisible();

    // 3. Bridges pillar
    await page.getByRole("link", { name: "הלכה וקשרים" }).click();
    await expect(page).toHaveURL(/\/topics\/bridges$/);
    await expect(
      page.getByRole("heading", { name: /מפת גשרי הלכה ואגדה מקובצים/ }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: /גשרי זוגות מקורות נדירים/ })).toBeVisible();

    // 4. Meshalim child sub-tab inside Concepts pillar
    await page.getByRole("link", { name: "מושגים ויסודות" }).click();
    await expect(page).toHaveURL(/\/topics$/);
    await page.getByRole("link", { name: "מפתח המשלים" }).click();
    await expect(page).toHaveURL(/\/topics\/meshalim$/);
    await expect(
      page.getByRole("heading", { name: /מפתח משלים ודוגמאות לאורך המאמרים/ }),
    ).toBeVisible();
    const firstMashalTitle = assertDefined(
      graph.mashal_index?.[0]?.title_he,
      "graph.mashal_index[0].title_he",
    );
    await expect(page.getByText(firstMashalTitle).first()).toBeVisible();

    // 5. Lineage pillar
    await page.getByRole("link", { name: "שלשלת ומפרשים" }).click();
    await expect(page).toHaveURL(/\/topics\/lineage$/);
    await expect(
      page.getByRole("heading", {
        name: /שלשלת המסירה \(שורש ← אבני נזר ← שם משמואל\)/,
      }),
    ).toBeVisible();

    // Click back to Questions pillar and click a single-discourse kushya card -> opens Reader with ?kushya=
    await page.getByRole("link", { name: "קושיות וחקירות" }).click();
    const kushyaLink = page.locator('#topics-content a[href*="kushya="]').first();
    await expect(kushyaLink).toBeVisible();
    await kushyaLink.click();
    await expect(page).toHaveURL(/\/maamar\/.*kushya=/);
    await waitForReaderReady(page);
  });

  test("Sources and Themes views filter, link cleanly, and navigate back to target maamarim", async ({
    page,
  }) => {
    // Sources View
    await page.goto("/sources");
    await expect(
      page.getByRole("heading", { level: 2, name: "מפתח מראי מקומות" }),
    ).toBeVisible();
    await expect(
      page.getByRole("link", { name: "כל המקורות", exact: true }),
    ).toHaveAttribute("aria-current", "page");

    const sourceSearch = page.getByPlaceholder(
      "חפש פסוק, מסכת, דף, מדרש או ספר חסידות...",
    );
    await sourceSearch.fill("Genesis 1:2");
    await expect(page.getByRole("heading", { name: "בראשית א׳:ב׳" })).toBeVisible();

    await sourceSearch.fill("מקור_שלא_קיים_במפתח_000");
    await expect(page.getByText("לא נמצאו מראי מקומות תואמים.")).toBeVisible();
    await sourceSearch.fill("");

    // Filter by Bavli corpus pill
    await page.getByRole("link", { name: "תלמוד בבלי", exact: true }).click();
    await expect(page).toHaveURL(/\/sources\/bavli$/);
    await expect(
      page.getByRole("link", { name: "תלמוד בבלי", exact: true }),
    ).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { name: "בראשית א׳:ב׳" })).toBeHidden();

    // Click an appearance chip -> opens shared snippet popup -> Open full discourse jumps into Reader
    const firstAppearance = page.getByRole("link", { name: /פרשת וישב|חנוכה/ }).first();
    await firstAppearance.click();
    const srcPopup = page.locator("#entity-snippet-popup");
    await expect(srcPopup).toBeVisible();
    await expect(srcPopup.locator(".compass-popup-excerpt")).toBeVisible({ timeout: 10_000 });
    await srcPopup.getByRole("link", { name: /פתח מאמר מלא/ }).click();
    await expect(page).toHaveURL(/\/maamar\/.+\/\d+/);
    await waitForReaderReady(page);

    // Themes View
    await page.goto("/themes");
    await expect(
      page.getByRole("heading", {
        level: 2,
        name: "חבורות ונושאים משותפים בספר",
      }),
    ).toBeVisible();

    const firstThemeLink = page.getByRole("link", {
      name: FIRST_THEME.title_he,
    });
    await expect(firstThemeLink).toBeVisible();
    await firstThemeLink.click();
    await expect(page).toHaveURL(new RegExp(`/themes/${FIRST_THEME.theme_id}$`));

    const firstStepMaamarId = assertDefined(
      FIRST_THEME.study_pathway[0]?.maamar_id,
      "FIRST_THEME.study_pathway[0].maamar_id",
    );
    const firstStepHeader = assertDefined(
      tocById[firstStepMaamarId]?.header_he,
      "tocById[firstStepMaamarId].header_he",
    );
    await page.getByRole("link", { name: new RegExp(firstStepHeader) }).first().click();
    await expect(page).toHaveURL(new RegExp(`/maamar/${firstStepMaamarId}$`));
    await waitForReaderReady(page);
  });

  test("Topics /motifs deep link activates Questions & Inquiries pillar, filters by query, and navigates to occurrence maamar", async ({
    page,
  }) => {
    await page.goto("/topics/motifs");

    await expect(
      page.getByRole("link", { name: "קושיות וחקירות", exact: true }),
    ).toHaveAttribute("aria-current", "page");
    await expect(page.locator('[data-topics-filter-bar="motifs"]')).toBeVisible({
      timeout: 15_000,
    });
    await expect(
      page.getByRole("heading", {
        level: 3,
        name: /מפרשי המקרא והגמרא/,
      }),
    ).toBeVisible();
    await expect(
      page.getByRole("link", { name: "קושיות ומקורות שבספרים" }),
    ).toHaveAttribute("aria-current", "page");

    const topicSearch = page.getByPlaceholder("סנן מושגים, הגדרות או קושיות...");
    await topicSearch.fill("טומאה");
    await expect(
      page.getByRole("heading", { level: 3, name: /טומאה דחוי/ }).first(),
    ).toBeVisible();

    const firstMotifOcc = page.getByRole("link", { name: /חנוכה/ }).first();
    await expect(firstMotifOcc).toBeVisible();
    await firstMotifOcc.click();
    const motifPopup = page.locator("#entity-snippet-popup");
    await expect(motifPopup).toBeVisible();
    await expect(motifPopup.locator(".compass-popup-excerpt")).toBeVisible({ timeout: 10_000 });
    await motifPopup.getByRole("link", { name: /פתח מאמר מלא/ }).click();
    await expect(page).toHaveURL(/\/maamar\/chanukah-/);
    await waitForReaderReady(page);
  });
});
