import {
  test,
  expect,
  waitForReaderReady,
  selectSubstringInLocator,
} from "./fixtures.js";
import { FIRST_MAAMAR_ID, loadMaamar } from "./corpus.js";
import fs from "node:fs";
import path from "node:path";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);

test.describe("Mistake Reporting & AI Prompt Collection UI", () => {
  test("reports from segment gutter with optional empty context & with context, persists across reload, and edits/deletes", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const openMistakesBtn = page.getByRole("button", {
      name: /דיווח על שגיאות ורשימת תיקונים/,
    });

    // 1. Report from segment 2 gutter with NO context (context is optional!)
    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    await seg2.getByRole("button", { name: /דווח שגיאה בקטע/ }).click();

    const modal = page.getByRole("dialog", {
      name: "דיווח שגיאות ואיסוף תיקונים",
    });
    await expect(modal).toBeVisible();

    await modal.getByText("פיסוק / חלוקה", { exact: true }).click();
    await expect(
      modal.getByRole("radio", { name: "פיסוק / חלוקה" })
    ).toBeChecked();
    await modal.getByRole("button", { name: "שמור לרשימה" }).click();

    await expect(page.getByRole("status")).toContainText("הדיווח נשמר (סה״כ 1)");
    await expect(
      modal.getByRole("tab", { name: "רשימת שגיאות (1)" })
    ).toHaveAttribute("aria-selected", "true");
    await expect(openMistakesBtn).toContainText("1");

    // Close modal, reload, and verify persistence
    await modal.getByRole("button", { name: "סגור" }).click();
    await expect(modal).toBeHidden();

    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(openMistakesBtn).toContainText("1");

    // Open queue, edit item to add context, then delete it
    await openMistakesBtn.click();
    await expect(modal).toBeVisible();
    await expect(
      modal.getByRole("tab", { name: "רשימת שגיאות (1)" })
    ).toHaveAttribute("aria-selected", "true");

    await modal.getByRole("button", { name: "ערוך" }).click();
    await expect(
      modal.getByRole("tab", { name: "עריכת דיווח" })
    ).toHaveAttribute("aria-selected", "true");

    await modal
      .getByLabel("הסבר / הקשר נוסף (אופציונלי)")
      .fill("חסר פסיק אחרי תיבת וכו׳");
    await modal.getByRole("button", { name: "עדכן דיווח" }).click();
    await expect(page.getByRole("status")).toContainText("הדיווח עודכן");
    await expect(modal.getByText("חסר פסיק אחרי תיבת וכו׳")).toBeVisible();

    await modal.getByRole("button", { name: "מחק" }).click();
    await expect(page.getByRole("status")).toContainText("הדיווח הוסר");
    await expect(modal.getByText(/אין עדיין שגיאות שמורות/)).toBeVisible();
  });

  test("reports from text selection, citation drawer, and pinned tooltip, preserves draft on language switch, and copies AI prompt & exports/imports JSON", async ({
    page,
    context,
    browser,
  }, testInfo) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const modal = page.getByRole("dialog", {
      name: /דיווח שגיאות ואיסוף תיקונים|Mistake Reporter & Collection/,
    });

    // 1. Report from text selection toolbar (short Hebrew phrase)
    const snippet = "סוּמָא מוֹלִיד";
    await selectSubstringInLocator(page, seg2.locator("p").first(), snippet);
    const selToolbar = page.getByRole("toolbar", { name: "פעולות טקסט נבחר" });
    await expect(selToolbar).toBeVisible();
    await selToolbar.getByRole("button", { name: /דווח שגיאה/ }).click();

    await expect(modal).toBeVisible();
    await expect(
      modal.getByLabel("טקסט מסומן / ציטוט (אופציונלי)")
    ).toHaveValue(snippet);

    // Switch UI language to English while modal is open and verify draft preservation
    await page.keyboard.press("l");
    await expect(
      modal.getByLabel("Quoted / Selected Text (optional)")
    ).toHaveValue(snippet);
    await modal
      .getByLabel("Optional Context")
      .fill("Check nikud on סומא");
    await modal.getByRole("button", { name: "Save to Collection" }).click();
    await expect(page.getByRole("status")).toContainText("Mistake saved (1 total)");

    // Switch back to Hebrew and close modal
    await page.keyboard.press("l");
    await modal.getByRole("button", { name: "סגור" }).click();

    // 2. Report from pinned inline abbreviation tooltip (כמ"ש -> rashei_tevos)
    const abbrEl = seg2.getByText(/^כמ"ש/).first();
    await abbrEl.scrollIntoViewIfNeeded();
    await abbrEl.click();
    const tooltip = page.getByRole("tooltip");
    await expect(tooltip).toBeVisible();
    await tooltip.getByRole("button", { name: /דווח על שגיאה/ }).click();

    await expect(modal).toBeVisible();
    await expect(
      modal.getByRole("radio", { name: "ראשי תיבות" })
    ).toBeChecked();
    await modal.getByRole("button", { name: "שמור לרשימה" }).click();
    await expect(page.getByRole("status")).toContainText("הדיווח נשמר (סה״כ 2)");
    await modal.getByRole("button", { name: "סגור" }).click();

    // 3. Report from Citation Slip (?footnote=1 -> Verification tab -> citation category)
    await seg2.getByRole("link", { name: "1", exact: true }).click();
    const drawer = page.getByRole("dialog", { name: /עיין בפנים/ });
    await expect(drawer).toBeVisible();
    await drawer.getByRole("tab", { name: "אימות" }).click();
    await drawer.getByRole("button", { name: /דווח על שגיאה/ }).click();

    await expect(modal).toBeVisible();
    await expect(
      modal.getByRole("radio", { name: "מראה מקום / ציטוט" })
    ).toBeChecked();
    await modal
      .getByLabel("הסבר / הקשר נוסף (אופציונלי)")
      .fill("ציטוט לא מדויק");
    await modal.getByRole("button", { name: "שמור לרשימה" }).click();
    await expect(page.getByRole("status")).toContainText("הדיווח נשמר (סה״כ 3)");

    // Close drawer behind modal (Escape or close button)
    // Filter by category in queue
    await modal.getByRole("button", { name: "ניקוד (1)" }).click();
    await expect(modal.getByText("Check nikud on סומא")).toBeVisible();
    await expect(modal.getByText("ציטוט לא מדויק")).toBeHidden();
    await modal.getByRole("button", { name: "הכל (3)" }).click();
    await expect(modal.getByText("ציטוט לא מדויק")).toBeVisible();

    // Copy for AI prompt
    await modal.getByRole("button", { name: /העתק לפרומפט \(3\)/ }).click();
    await expect(page.getByRole("status")).toContainText("הועתקו 3 דיווחים");
    const promptText = await page.evaluate(() => navigator.clipboard.readText());
    expect(promptText).toContain("Please fix the following reported mistakes in Shem MiShmuel (3 items):");
    expect(promptText).toContain("**[citation]**");
    expect(promptText).toContain("**[rashei_tevos]**");
    expect(promptText).toContain("**[nikud]**");
    expect(promptText).toContain(FIRST_MAAMAR_ID);
    expect(promptText).toContain("Check nikud on סומא");

    // Export JSON and import into a clean context
    const downloadPromise = page.waitForEvent("download");
    await modal.getByRole("button", { name: "הורד JSON" }).click();
    const download = await downloadPromise;
    const exportPath = path.join(testInfo.outputDir, "mistakes-export.json");
    await download.saveAs(exportPath);
    const exported = JSON.parse(fs.readFileSync(exportPath, "utf-8"));
    expect(exported.version).toBe(1);
    expect(exported.count).toBe(3);

    // Clear all two-step inline confirmation (cancel then confirm)
    await modal.getByRole("button", { name: "נקה הכל" }).click();
    await expect(modal.getByText("למחוק את כל 3 הדיווחים השמורים?")).toBeVisible();
    await modal.getByRole("button", { name: "ביטול" }).click();
    await expect(modal.getByText("ציטוט לא מדויק")).toBeVisible();

    await modal.getByRole("button", { name: "נקה הכל" }).click();
    await modal.getByRole("button", { name: "אשר מחיקה" }).click();
    await expect(page.getByRole("status")).toContainText("רשימת השגיאות נוקתה");
    await expect(modal.getByText(/אין עדיין שגיאות שמורות/)).toBeVisible();

    // Import into clean browser context + test invalid JSON error
    const cleanContext = await browser.newContext();
    const cleanPage = await cleanContext.newPage();
    await cleanPage.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (r) =>
      r.abort()
    );
    await cleanPage.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(cleanPage, firstMaamar.title.header_he);

    // Open via keyboard shortcut R
    await cleanPage.keyboard.press("r");
    const cleanModal = cleanPage.getByRole("dialog", {
      name: "דיווח שגיאות ואיסוף תיקונים",
    });
    await expect(cleanModal).toBeVisible();
    await cleanModal.getByRole("tab", { name: /רשימת שגיאות/ }).click();

    await cleanModal.getByLabel("ייבוא JSON").setInputFiles(exportPath);
    await expect(cleanPage.getByRole("status")).toContainText("יובאו 3 דיווחים");
    await expect(
      cleanModal.getByRole("tab", { name: "רשימת שגיאות (3)" })
    ).toBeVisible();

    const badPath = path.join(testInfo.outputDir, "bad-mistakes.json");
    fs.writeFileSync(badPath, "{invalid-json", "utf-8");
    await cleanModal.getByLabel("ייבוא JSON").setInputFiles(badPath);
    await expect(cleanPage.getByRole("status")).toContainText("Invalid JSON");

    await cleanContext.close();
  });

  test("prepopulates selected text and character/raw offsets when clicking top-bar button, gutter button, or pressing R", async ({
    page,
    context,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const modal = page.getByRole("dialog", {
      name: "דיווח שגיאות ואיסוף תיקונים",
    });
    const openMistakesBtn = page.getByRole("button", {
      name: /דיווח על שגיאות ורשימת תיקונים/,
    });

    // 1. Seed 1 existing mistake so the queue is non-empty (verifies top-bar click with active selection opens Report tab, not Queue)
    await seg2.getByRole("button", { name: /דווח שגיאה בקטע/ }).click();
    await modal.getByRole("button", { name: "שמור לרשימה" }).click();
    await modal.getByRole("button", { name: "סגור" }).click();

    // 2. Select text in segment 2 and click the TOP-BAR report button
    const phrase1 = "הָיוּ הַבְּרוּאִים נִמְתָּחִין";
    await selectSubstringInLocator(page, seg2.locator("p").first(), phrase1);
    await openMistakesBtn.click();

    await expect(modal).toBeVisible();
    await expect(
      modal.getByRole("tab", { name: "דיווח חדש" })
    ).toHaveAttribute("aria-selected", "true");
    await expect(
      modal.getByLabel("טקסט מסומן / ציטוט (אופציונלי)")
    ).toHaveValue(phrase1);
    await expect(modal.getByText(/offset \d+–\d+/)).toBeVisible();
    await expect(modal.getByText(/raw \d+–\d+/)).toBeVisible();
    await modal.getByRole("button", { name: "שמור לרשימה" }).click();
    await expect(page.getByRole("status")).toContainText("הדיווח נשמר (סה״כ 2)");

    // Copy AI prompt and verify offsets are exported
    await modal.getByRole("button", { name: /העתק לפרומפט \(2\)/ }).click();
    const promptText = await page.evaluate(() => navigator.clipboard.readText());
    expect(promptText).toMatch(/container=`makor` · offset=`\d+–\d+` · raw=`\d+–\d+`/);
    await modal.getByRole("button", { name: "סגור" }).click();

    // 3. Select text in segment 2 and click the SEGMENT GUTTER flag button
    const phrase2 = "אֵין סוּמָא מוֹלִיד";
    await selectSubstringInLocator(page, seg2.locator("p").first(), phrase2);
    await seg2.getByRole("button", { name: /דווח שגיאה בקטע/ }).click();

    await expect(modal).toBeVisible();
    await expect(
      modal.getByLabel("טקסט מסומן / ציטוט (אופציונלי)")
    ).toHaveValue(phrase2);
    await expect(modal.getByText(/raw \d+–\d+/)).toBeVisible();
    await modal.getByRole("button", { name: "סגור" }).click();

    // 4. Select text in segment 2 and press keyboard shortcut R
    await selectSubstringInLocator(page, seg2.locator("p").first(), phrase1);
    await page.keyboard.press("r");
    await expect(modal).toBeVisible();
    await expect(
      modal.getByLabel("טקסט מסומן / ציטוט (אופציונלי)")
    ).toHaveValue(phrase1);
    await expect(modal.getByText(/offset \d+–\d+/)).toBeVisible();
  });
});
