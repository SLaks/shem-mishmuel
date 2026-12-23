import { FIRST_MAAMAR_ID, RICH_MAAMAR_ID, SECOND_MAAMAR_ID, loadMaamar } from "./corpus.ts";
import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const secondMaamar = loadMaamar(SECOND_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);

test.describe("Table of Contents, Axes, Search & Return Trail", () => {
  test("displays 4 ToC axes, switches groupings, and updates URL + aria-current", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    const axisNav = toc.getByRole("navigation", { name: "סידור תוכן העניינים" });

    const parshaTab = axisNav.getByRole("link", { name: "פרשה ומועד" });
    const yearTab = axisNav.getByRole("link", { name: "לפי שנים" });
    const occasionsTab = axisNav.getByRole("link", { name: "זמנים וד׳ פרשיות" });
    const headersTab = axisNav.getByRole("link", { name: "כותרות" });

    await expect(parshaTab).toHaveAttribute("aria-current", "true");
    await expect(toc.getByText("פרשת וישב").first()).toBeVisible();

    await yearTab.click();
    await expect(page).toHaveURL(/axis=year/);
    await expect(yearTab).toHaveAttribute("aria-current", "true");
    await expect(toc.getByText('שנת תער"א').first()).toBeVisible();

    await occasionsTab.click();
    await expect(page).toHaveURL(/axis=occasions/);
    await expect(occasionsTab).toHaveAttribute("aria-current", "true");
    await expect(toc.getByRole("button", { name: /זאת חנוכה/ }).first()).toBeVisible();

    await headersTab.click();
    await expect(page).toHaveURL(/axis=headers/);
    await expect(headersTab).toHaveAttribute("aria-current", "true");
    await expect(toc.getByText("כל כותרות המאמרים")).toBeVisible();
  });

  test("filters ToC by Hebrew keyword, numeric year, and English section, syncs ?q, and shows empty state", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    const searchBox = toc.getByPlaceholder(/חיפוש בכותרת/);

    // Filter by Hebrew keyword
    await searchBox.fill("פורענות שכם");
    await expect(
      toc.getByRole("link", { name: new RegExp(firstMaamar.title.header_he) }),
    ).toBeVisible();
    await expect(
      toc.getByRole("link", { name: new RegExp(secondMaamar.title.header_he) }),
    ).toBeHidden();
    await expect(page).toHaveURL(/[?&]q=/);

    // Filter by numeric year
    await searchBox.fill("5680");
    await expect(
      toc.getByRole("link", { name: new RegExp(richMaamar.title.header_he) }),
    ).toBeVisible();
    await expect(
      toc.getByRole("link", { name: new RegExp(firstMaamar.title.header_he) }),
    ).toBeHidden();

    // Filter by English section name
    await searchBox.fill("Chanukah");
    await expect(toc.getByText("חנוכה").first()).toBeVisible();

    // Empty state on non-matching query
    await searchBox.fill("קישקוש_שאינו_קיים_בספר_12345");
    await expect(toc.getByText("לא נמצאו מאמרים התואמים לחיפוש.")).toBeVisible();

    // Clear restores list (expand first section/year since ToC defaults to collapsed)
    await searchBox.fill("");
    await toc.locator(".toc-section-header").first().click();
    await toc.locator(".toc-section-block").first().locator(".toc-year-toggle").first().click();
    await expect(
      toc.getByRole("link", { name: new RegExp(secondMaamar.title.header_he) }),
    ).toBeVisible();
  });

  test("navigating via ToC shows Return Trail banner and dismisses/returns cleanly", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}/2`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    await toc.getByRole("button", { name: /פרשת וישב/ }).click();
    const richSectionHeader = toc.locator(".toc-section-header").first();
    await expect(richSectionHeader).toHaveAttribute("aria-expanded", "true");
    // Expand the year group containing richMaamar (vayeshev-5680-01 -> year 5680 / תר״פ)
    await toc
      .locator(".toc-section-block")
      .first()
      .getByRole("button", { name: /תר״פ|תר"פ/ })
      .click();
    const richLink = toc.getByRole("link", {
      name: new RegExp(`מקורות.*${richMaamar.title.header_he}`),
    });
    await richLink.click();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(richLink).toHaveAttribute("aria-current", "page");

    // Return Trail appears pointing back to the first discourse
    const trailLink = page
      .getByRole("main")
      .getByRole("article")
      .getByRole("link", { name: firstMaamar.title.header_he });
    await expect(trailLink).toBeVisible();

    await trailLink.click();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${FIRST_MAAMAR_ID}/2$`));

    // Navigate again and clear the return trail banner
    await richLink.click();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(trailLink).toBeVisible();
    await page
      .getByRole("main")
      .getByRole("article")
      .getByRole("button", { name: "ביטול" })
      .click();
    await expect(trailLink).toBeHidden();
  });

  test("displays Continue Reading banner in ToC for prior reading position", async ({ page }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}/5`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    await expect(toc.getByText("המשך לימוד:")).toBeVisible();
    const continueLink = toc.getByRole("link", {
      name: richMaamar.title.header_he,
      exact: true,
    });
    await expect(continueLink).toBeVisible();

    await continueLink.click();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${RICH_MAAMAR_ID}/5$`));
  });

  test("collapses and expands ToC section and year headers, auto-expanding during search", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    const firstSectionHeader = toc.locator(".toc-section-header").first();
    const firstSectionBlock = toc.locator(".toc-section-block").first();
    const firstLinkInSection = firstSectionBlock.locator(".toc-maamar-btn").first();

    // All ToC nodes default to collapsed
    await expect(firstSectionHeader).toHaveAttribute("aria-expanded", "false");
    await expect(firstSectionBlock).toHaveClass(/collapsed/);
    await expect(firstLinkInSection).toBeHidden();

    // Expand the section and its first year group
    await firstSectionHeader.click();
    await expect(firstSectionHeader).toHaveAttribute("aria-expanded", "true");
    const firstYearToggle = firstSectionBlock.locator(".toc-year-toggle").first();
    const firstYearGroup = firstSectionBlock.locator(".toc-year-group").first();
    const firstYearItem = firstYearGroup.locator(".toc-maamar-btn").first();
    await expect(firstYearToggle).toHaveAttribute("aria-expanded", "false");
    await expect(firstYearItem).toBeHidden();

    await firstYearToggle.click();
    await expect(firstYearToggle).toHaveAttribute("aria-expanded", "true");
    await expect(firstLinkInSection).toBeVisible();

    // Collapse the section again
    await firstSectionHeader.click();
    await expect(firstSectionHeader).toHaveAttribute("aria-expanded", "false");
    await expect(firstSectionBlock).toHaveClass(/collapsed/);
    await expect(firstLinkInSection).toBeHidden();

    // Searching auto-expands matching items without losing manual collapse state
    const searchBox = toc.getByPlaceholder(/חיפוש בכותרת/);
    await searchBox.fill(firstMaamar.title.header_he);
    await expect(
      toc.getByRole("link", { name: new RegExp(firstMaamar.title.header_he) }),
    ).toBeVisible();

    // Clearing search restores the collapsed state
    await searchBox.fill("");
    await expect(firstSectionHeader).toHaveAttribute("aria-expanded", "false");
    await expect(firstLinkInSection).toBeHidden();

    // Re-expand section (year remains expanded) and verify year toggle collapse/expand
    await firstSectionHeader.click();
    await expect(firstSectionHeader).toHaveAttribute("aria-expanded", "true");
    await expect(firstYearItem).toBeVisible();

    await firstYearToggle.click();
    await expect(firstYearToggle).toHaveAttribute("aria-expanded", "false");
    await expect(firstYearItem).toBeHidden();

    await firstYearToggle.click();
    await expect(firstYearToggle).toHaveAttribute("aria-expanded", "true");
    await expect(firstYearItem).toBeVisible();
  });

  test("sticky-scrolls ToC section and year headers inside #toc-tree", async ({ page }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const tocTree = page.locator("#toc-tree");
    const firstBlock = tocTree.locator(".toc-section-block").first();
    const firstSectionHeader = firstBlock.locator(":scope > .toc-section-header");
    const firstYearToggle = firstBlock.locator(".toc-year-toggle").first();
    await firstSectionHeader.click();
    await firstYearToggle.click();

    const scrollMetrics = assertDefined(
      await tocTree.evaluate((tree) => {
        const block = tree.querySelector<HTMLElement>(".toc-section-block");
        const secHeader = block?.querySelector(":scope > .toc-section-header");
        const yearToggle = block?.querySelector(".toc-year-toggle");
        if (!block || !secHeader || !yearToggle) return null;

        // Scroll slightly into the first section so both headers stick
        const scrollTarget = Math.min(180, Math.max(40, block.offsetHeight - 120));
        tree.scrollTop = scrollTarget;

        const treeRect = tree.getBoundingClientRect();
        const secRect = secHeader.getBoundingClientRect();
        const yearRect = yearToggle.getBoundingClientRect();
        return {
          scrollTop: tree.scrollTop,
          secComputedPosition: getComputedStyle(secHeader).position,
          yearComputedPosition: getComputedStyle(yearToggle).position,
          treeTop: treeRect.top,
          secTop: secRect.top,
          secBottom: secRect.bottom,
          yearTop: yearRect.top,
        };
      }),
      "scrollMetrics",
    );

    expect(scrollMetrics.scrollTop).toBeGreaterThan(0);
    expect(scrollMetrics.secComputedPosition).toBe("sticky");
    expect(scrollMetrics.yearComputedPosition).toBe("sticky");
    expect(Math.abs(scrollMetrics.secTop - scrollMetrics.treeTop)).toBeLessThanOrEqual(2);
    expect(Math.abs(scrollMetrics.yearTop - scrollMetrics.secBottom)).toBeLessThanOrEqual(2);
  });
});
