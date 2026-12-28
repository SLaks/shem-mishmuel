import { assertDefined, expect, stripNikud, test, waitForReaderReady } from "./fixtures.ts";
import { FIRST_MAAMAR_ID, loadMaamar } from "./corpus.ts";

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
      () =>
        new Promise<void>((r) => {
          requestAnimationFrame(() => {
            requestAnimationFrame(() => {
              r();
            });
          });
        }),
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
    const glossText = assertDefined(
      firstMaamar.segments[1]?.glosses_he?.[0]?.gloss_he,
      "firstMaamar.segments[1].glosses_he[0].gloss_he",
    );
    const inlineGloss = seg2.getByText(/סוּמָא מוֹלִיד סוּמָא/).first();
    await inlineGloss.click();
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText(glossText);

    await page.keyboard.press("Escape");
    await expect(tooltip).toBeHidden();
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
    const stripNk = (s: string | null | undefined): string =>
      stripNikud(s).replace(/\u05BE/g, "");

    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const sixthSup = seg2.getByRole("link", { name: "6", exact: true }).first();
    await sixthSup.scrollIntoViewIfNeeded();
    await page.evaluate(
      () =>
        new Promise<void>((r) => {
          requestAnimationFrame(() => {
            requestAnimationFrame(() => {
              r();
            });
          });
        }),
    );
    await sixthSup.hover();

    const previewTooltip = page.getByRole("tooltip");
    await expect(previewTooltip).toBeVisible({ timeout: 2000 });
    await expect(previewTooltip).toContainText("בראשית רבה פ״ה:ב׳");

    const previewMark = previewTooltip.locator("mark").first();
    await expect(previewMark).toBeVisible();
    expect(stripNk(await previewMark.innerText())).toContain("בואו ונפזר עצמנו");
  });

  test("diplomatic print typos underline, combine in popover, support inline [צ״ל], nikud, quiet markup, and cite nesting", async ({
    page,
  }) => {
    await page.goto("/maamar/chanukah-5675-02");
    const seg3 = page.getByRole("region", { name: "אות ג׳" });
    await expect(seg3).toBeVisible();

    // Nikud-only homograph fixes in this segment are rendered correctly
    await expect(seg3).toContainText("מָכוֹן");
    await expect(seg3).not.toContainText("מְכַוֵּן");
    await expect(seg3).toContainText("שֶׁמֶן");

    // Inline [צ״ל] brackets are hidden visually by default
    await expect(seg3.getByText("[צ״ל חִיצוֹנִים]")).toBeHidden();
    expect(await seg3.innerText()).not.toContain("[צ״ל חִיצוֹנִים]");

    const typoEl = seg3.getByText(/^חוּצּוּנִים/);
    await expect(typoEl).toBeVisible();
    await typoEl.scrollIntoViewIfNeeded();
    await page.evaluate(
      () =>
        new Promise<void>((r) => {
          requestAnimationFrame(() => {
            requestAnimationFrame(() => {
              r();
            });
          });
        }),
    );

    // Rubric degree indicator (::after "°") renders cleanly at rest (without cutting underlines)
    const afterBefore = await typoEl.evaluate((el) => {
      const cs = getComputedStyle(el, "::after");
      return { content: cs.content, display: cs.display };
    });
    expect(afterBefore.content).toContain("°");
    expect(afterBefore.display).not.toBe("none");

    // Clicking opens unified tooltip with both typo correction and enclosing term gloss
    await typoEl.click();
    const tooltip = page.getByRole("tooltip");
    await expect(tooltip).toBeVisible();
    await expect(tooltip).toContainText("טעות דפוס · צ״ל:");
    await expect(tooltip).toContainText("חִיצוֹנִים");
    await expect(tooltip).toContainText("חיצונים");
    await expect(tooltip).toContainText("מכון משכן חוצונים");

    await page.keyboard.press("Escape");
    await expect(tooltip).toBeHidden();

    // Enable inline typo brackets in Display Prefs and verify reload persistence
    await page.getByRole("button", { name: /הגדרות תצוגה/ }).click();
    const prefsDialog = page.getByRole("dialog", { name: /הגדרות תצוגה/ });
    await expect(prefsDialog).toBeVisible();
    const inlineTypoCb = prefsDialog.getByRole("checkbox", {
      name: "הצגת תיקוני דפוס [צ״ל] בגוף הטקסט",
    });
    await expect(inlineTypoCb).not.toBeChecked();
    await inlineTypoCb.check();
    await expect(seg3.getByText("[צ״ל חִיצוֹנִים]")).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(prefsDialog).toBeHidden();

    await page.reload();
    const seg3Reloaded = page.getByRole("region", { name: "אות ג׳" });
    await expect(seg3Reloaded.getByText("[צ״ל חִיצוֹנִים]")).toBeVisible();

    // Toggling nikud off via Display Prefs strips pointing inside inline [צ״ל] bracket too
    const prefsBtn = page.getByRole("button", { name: /הגדרות תצוגה/ });
    await prefsBtn.click();
    await page.getByRole("button", { name: "ניקוד", exact: true }).click();
    await expect(seg3Reloaded.getByText("[צ״ל חיצונים]")).toBeVisible();
    await page.getByRole("button", { name: "ניקוד", exact: true }).click();
    await expect(seg3Reloaded.getByText("[צ״ל חִיצוֹנִים]")).toBeVisible();

    // Turn off inline brackets & turn on Quiet Markup to verify resting ::after hides cleanly
    await prefsDialog
      .getByRole("checkbox", { name: "הצגת תיקוני דפוס [צ״ל] בגוף הטקסט" })
      .uncheck();
    await prefsDialog.getByRole("checkbox", { name: /מצב דף חלק/ }).check();
    await page.keyboard.press("Escape");
    await expect(prefsDialog).toBeHidden();

    const quietEl = seg3Reloaded.getByText(/^חוּצּוּנִים/);
    await expect
      .poll(() => quietEl.evaluate((el) => getComputedStyle(el, "::after").display))
      .toBe("none");

    // Nested typo inside an explicit citation link opens typo tooltip instead of footnote drawer
    await page.goto("/maamar/vayeshev-5672-01");
    const seg2Vay = page.getByRole("region", { name: "אות ב׳" });
    await expect(seg2Vay).toBeVisible();
    const nestedTypo = seg2Vay.getByText(/^מַלְאָכִים/);
    await nestedTypo.scrollIntoViewIfNeeded();
    await nestedTypo.click();

    const nestedTip = page.getByRole("tooltip");
    await expect(nestedTip).toBeVisible();
    await expect(nestedTip).toContainText("טעות דפוס · צ״ל:");
    await expect(nestedTip).toContainText("מְלָכִים");
    expect(page.url()).not.toContain("footnote=");
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });
});
