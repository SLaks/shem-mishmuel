import {
  test,
  expect,
  waitForReaderReady,
  selectSubstringInLocator,
} from "./fixtures.js";
import {
  FIRST_MAAMAR_ID,
  RICH_MAAMAR_ID,
  loadMaamar,
} from "./corpus.js";
import fs from "node:fs";
import path from "node:path";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);

test.describe("Active Study Tools: Bookmarks, Notes, Highlights, Attribution Copy & Study Hub", () => {
  test("bookmarks segment, persists across reload, lists & jumps from Study Hub, and toggles off", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const bmBtn = seg2.getByRole("button", { name: "סימניה" });
    await expect(bmBtn).toHaveAttribute("aria-pressed", "false");

    await bmBtn.click();
    await expect(bmBtn).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("status")).toContainText("הסימניה נוספה");
    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    await toc.getByRole("button", { name: /פרשת וישב/ }).click();
    await toc.locator(".toc-section-block").first().locator(".toc-year-toggle").first().click();
    await expect(toc.getByTitle("סימניה")).toBeVisible();

    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(bmBtn).toHaveAttribute("aria-pressed", "true");

    // Navigate to another discourse, open Study Hub, and jump back via bookmark
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    await page
      .getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ })
      .click();
    const hub = page.getByRole("dialog", { name: /הלימוד שלי/ });
    await expect(hub).toBeVisible();
    await expect(hub.getByRole("tab", { name: "סימניות (1)" })).toHaveAttribute(
      "aria-selected",
      "true"
    );

    await hub
      .getByRole("link", { name: new RegExp(firstMaamar.title.header_he) })
      .click();
    await expect(hub).toBeHidden();
    await expect(page).toHaveURL(new RegExp(`/maamar/${FIRST_MAAMAR_ID}/2$`));

    // Toggle bookmark off
    await seg2.getByRole("button", { name: "סימניה" }).click();
    await expect(seg2.getByRole("button", { name: "סימניה" })).toHaveAttribute(
      "aria-pressed",
      "false"
    );
    await expect(page.getByRole("status")).toContainText("הסימניה הוסרה");
  });

  test("creates, edits, cancels, persists, lists in Study Hub, and deletes personal segment notes", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    await seg2.getByRole("button", { name: "הערה" }).click();

    const textarea = seg2.getByPlaceholder(/כתוב כאן חידוש/);
    await expect(textarea).toBeVisible();
    await textarea.fill("הערה חשובה לבדיקת ממשק");
    await seg2.getByRole("button", { name: "שמור" }).click();

    await expect(page.getByRole("status")).toContainText("ההערה נשמרה");
    await expect(seg2.getByText("הערה חשובה לבדיקת ממשק")).toBeVisible();

    // Persists across reload
    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(seg2.getByText("הערה חשובה לבדיקת ממשק")).toBeVisible();

    // Listed in Study Hub Notes tab
    await page
      .getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ })
      .click();
    const hub = page.getByRole("dialog", { name: /הלימוד שלי/ });
    await hub.getByRole("tab", { name: "הערות אישיות (1)" }).click();
    await expect(hub.getByText("הערה חשובה לבדיקת ממשק")).toBeVisible();
    await hub.getByRole("button", { name: "סגור" }).click();

    // Edit and cancel preserves original saved text
    await seg2.getByRole("button", { name: "ערוך" }).click();
    await seg2.getByPlaceholder(/כתוב כאן חידוש/).fill("טקסט שיימחק בביטול");
    await seg2.getByRole("button", { name: "ביטול" }).click();
    await expect(seg2.getByText("הערה חשובה לבדיקת ממשק")).toBeVisible();
    await expect(seg2.getByText("טקסט שיימחק בביטול")).toBeHidden();

    // Edit and delete removes note permanently
    await seg2.getByRole("button", { name: "ערוך" }).click();
    await seg2.getByRole("button", { name: "מחק" }).click();
    await expect(seg2.getByText("הערה חשובה לבדיקת ממשק")).toBeHidden();

    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(seg2.getByText("הערה חשובה לבדיקת ממשק")).toBeHidden();
  });

  test("copies passage with attribution URL and manages text selection highlights", async ({
    page,
    context,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    await seg2.getByRole("button", { name: "העתק עם מקור" }).click();
    await expect(page.getByRole("status")).toContainText(
      "הועתק ללוח עם מראה מקום"
    );

    const copied = await page.evaluate(() => navigator.clipboard.readText());
    expect(copied).toContain("— שם משמואל");
    expect(copied).toContain(firstMaamar.title.header_he);
    expect(copied).toContain(`/maamar/${FIRST_MAAMAR_ID}/2`);

    // Text selection floating toolbar & highlight creation + deletion
    const snippet = "הָיוּ הַבְּרוּאִים נִמְתָּחִין וְהוֹלְכִין";
    await selectSubstringInLocator(page, seg2.locator("p").first(), snippet);

    const selToolbar = page.getByRole("toolbar", { name: "פעולות טקסט נבחר" });
    await expect(selToolbar).toBeVisible();
    await expect(
      selToolbar.getByRole("button", { name: /העתק עם מקור/ })
    ).toBeVisible();
    await selToolbar.getByRole("button", { name: /הדגש/ }).click();

    await expect(page.getByRole("status")).toContainText("ההדגשה נשמרה");
    await expect(seg2.getByText(`“${snippet}”`)).toBeVisible();

    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(seg2.getByText(`“${snippet}”`)).toBeVisible();

    // Remove highlight
    await seg2.getByTitle("מחק").click();
    await expect(seg2.getByText(`“${snippet}”`)).toBeHidden();
  });

  test("Study Hub tracks progress and supports full JSON backup export/import + invalid JSON handling", async ({
    page,
    browser,
  }, testInfo) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    // Populate learned, bookmark, and note
    await page
      .getByRole("navigation", { name: "ניווט במאמר" })
      .getByRole("button", { name: "סמן כנלמד" })
      .click();

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    await seg2.getByRole("button", { name: "סימניה" }).click();
    await seg2.getByRole("button", { name: "הערה" }).click();
    await seg2.getByPlaceholder(/כתוב כאן חידוש/).fill("גיבוי הערה לבדיקה");
    await seg2.getByRole("button", { name: "שמור" }).click();

    await page
      .getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ })
      .click();
    const hub = page.getByRole("dialog", { name: /הלימוד שלי/ });
    await expect(hub).toBeVisible();

    // Learned Progress tab
    await hub.getByRole("tab", { name: /מעקב לימוד \(1\// }).click();
    await expect(hub.getByText(/^1 \/ \d+ \(/)).toBeVisible();
    await expect(
      hub.getByRole("link", { name: new RegExp(firstMaamar.title.header_he) })
    ).toBeVisible();

    // Export JSON backup
    await hub.getByRole("tab", { name: "גיבוי ואופליין" }).click();
    const downloadPromise = page.waitForEvent("download");
    await hub.getByRole("button", { name: "ייצוא JSON" }).click();
    const download = await downloadPromise;

    const exportPath = path.join(testInfo.outputDir, "study-backup.json");
    await download.saveAs(exportPath);
    const parsed = JSON.parse(fs.readFileSync(exportPath, "utf-8"));
    expect(parsed.version).toBe(1);
    expect(parsed.learned).toContain(FIRST_MAAMAR_ID);
    expect(parsed.bookmarks).toHaveLength(1);
    expect(parsed.notes[`${FIRST_MAAMAR_ID}:2`]?.text).toBe("גיבוי הערה לבדיקה");

    // Import into a brand new clean context
    const cleanContext = await browser.newContext();
    const cleanPage = await cleanContext.newPage();
    await cleanPage.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (r) =>
      r.abort()
    );
    await cleanPage.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(cleanPage, firstMaamar.title.header_he);

    await expect(
      cleanPage
        .getByRole("navigation", { name: "ניווט במאמר" })
        .getByRole("button", { name: "סמן כנלמד" })
    ).toHaveAttribute("aria-pressed", "false");

    await cleanPage
      .getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ })
      .click();
    const cleanHub = cleanPage.getByRole("dialog", { name: /הלימוד שלי/ });
    await cleanHub.getByRole("tab", { name: "גיבוי ואופליין" }).click();

    await cleanHub.getByLabel("ייבוא JSON").setInputFiles(exportPath);
    await expect(cleanPage.getByRole("status")).toContainText("✓");

    // Invalid JSON file produces graceful toast error without crashing
    const badPath = path.join(testInfo.outputDir, "bad-backup.json");
    fs.writeFileSync(badPath, "{invalid-json", "utf-8");
    await cleanHub.getByLabel("ייבוא JSON").setInputFiles(badPath);
    await expect(cleanPage.getByRole("status")).toContainText("Invalid JSON");

    await cleanHub.getByRole("button", { name: "סגור" }).click();
    await cleanPage.reload();
    await waitForReaderReady(cleanPage, firstMaamar.title.header_he);

    await expect(
      cleanPage
        .getByRole("navigation", { name: "ניווט במאמר" })
        .getByRole("button", { name: "נלמד" })
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      cleanPage
        .getByRole("region", { name: "אות ב׳" })
        .getByRole("button", { name: "סימניה" })
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      cleanPage
        .getByRole("region", { name: "אות ב׳" })
        .getByText("גיבוי הערה לבדיקה")
    ).toBeVisible();

    await cleanContext.close();
  });
});
