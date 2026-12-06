import { test, expect, waitForReaderReady } from "./fixtures.js";
import { FIRST_MAAMAR_ID, loadMaamar } from "./corpus.js";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);

test.describe("Inline Annotations: Rashei Tevos, Term Glosses & Hover Previews", () => {
  test("hovering, clicking, and keyboard-activating abbreviations & term glosses shows accessible tooltips", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const tooltip = page.getByRole("tooltip");

    // Abbreviation hover & click: כמ"ש -> כמו שכתוב
    const abbrEl = seg2.getByText(/^כמ"ש/).first();
    await abbrEl.scrollIntoViewIfNeeded();
    await page.evaluate(
      () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
    );
    await abbrEl.hover();
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("כמו שכתוב");

    // Move away hides unpinned hover tooltip
    await seg2.locator(".seg-num-pill").hover();
    await expect(tooltip).toBeHidden();

    // Click pins tooltip; Escape dismisses it
    await abbrEl.click();
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("כמו שכתוב");
    await page.keyboard.press("Escape");
    await expect(tooltip).toBeHidden();

    // Click again to pin, then click again on same abbreviation toggles off
    await abbrEl.click();
    await expect(tooltip).toBeVisible();
    await abbrEl.click();
    await expect(tooltip).toBeHidden();

    // Keyboard activation on focused abbreviation
    await abbrEl.focus();
    await page.keyboard.press("Enter");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("כמו שכתוב");
    await page.keyboard.press("Escape");
    await expect(tooltip).toBeHidden();

    // Term gloss inline click & chip sync ("שֶׁאֵין סוּמָא מוֹלִיד סוּמָא")
    const glossText = firstMaamar.segments[1].glosses_he[0].gloss_he;
    const inlineGloss = seg2.getByText(/סוּמָא מוֹלִיד סוּמָא/).first();
    await inlineGloss.click();
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(glossText);

    await page.keyboard.press("Escape");
    await expect(tooltip).toBeHidden();

    // Clicking gloss chip under "ביאור מונחים:" syncs back to the inline phrase in viewport
    const glossChip = seg2.getByText(
      `שאין סומא מוליד סומא — ${glossText}`
    );
    await expect(glossChip).toBeVisible();
    await glossChip.click();
    await expect(inlineGloss).toBeInViewport();
  });

  test("clicking an abbreviation nested inside a citation link opens tooltip without opening citation drawer", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    // "וגו'" inside the opening Genesis 2:1 citation phrase
    const nestedAbbr = seg2.getByText(/^וגו'/).first();
    await nestedAbbr.click();

    await expect(page.getByRole("tooltip")).toBeVisible();
    await expect(page.getByRole("tooltip")).toContainText("וגומר");
    await expect(page).not.toHaveURL(/footnote=/);
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });

  test("hovering a citation superscript displays preview tooltip and hides on mouse leave", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const firstSup = seg2.getByRole("link", { name: "1", exact: true });
    await firstSup.hover();

    const previewTooltip = page.getByRole("tooltip");
    await expect(previewTooltip).toBeVisible({ timeout: 2000 });
    await expect(previewTooltip).toContainText("בראשית ב׳:א׳");

    await page
      .getByRole("main")
      .getByRole("article")
      .getByRole("heading", { level: 2 })
      .hover();
    await expect(previewTooltip).toBeHidden();
  });

  test("hovering a longer citation highlights the quoted phrase inside a centered preview tooltip", async ({
    page,
  }) => {
    const stripNk = (s) => String(s || "").replace(/[\u0591-\u05C7]/g, "");

    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const sixthSup = seg2.getByRole("link", { name: "6", exact: true }).first();
    await sixthSup.scrollIntoViewIfNeeded();
    await page.evaluate(
      () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
    );
    await sixthSup.hover();

    const previewTooltip = page.getByRole("tooltip");
    await expect(previewTooltip).toBeVisible({ timeout: 2000 });
    await expect(previewTooltip).toContainText("בראשית רבה פ״ה:ב׳");

    const previewMark = previewTooltip.locator("mark").first();
    await expect(previewMark).toBeVisible();
    expect(stripNk(await previewMark.innerText())).toContain("בואו ונפזר עצמנו");
  });
});
