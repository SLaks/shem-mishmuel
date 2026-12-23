import fs from "node:fs";
import path from "node:path";
import type { StudyExport } from "../../web/study-store.ts";
import { FIRST_MAAMAR_ID, RICH_MAAMAR_ID, loadMaamar } from "./corpus.ts";
import {
  expect,
  selectSubstringInLocator,
  test,
  waitForReaderReady,
} from "./fixtures.ts";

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

    await page.getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ }).click();
    const hub = page.getByRole("dialog", { name: /הלימוד שלי/ });
    await expect(hub).toBeVisible();
    await expect(hub.getByRole("tab", { name: "סימניות (1)" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    await hub.getByRole("link", { name: new RegExp(firstMaamar.title.header_he) }).click();
    await expect(hub).toBeHidden();
    await expect(page).toHaveURL(new RegExp(`/maamar/${FIRST_MAAMAR_ID}/2$`));

    // Toggle bookmark off
    await seg2.getByRole("button", { name: "סימניה" }).click();
    await expect(seg2.getByRole("button", { name: "סימניה" })).toHaveAttribute(
      "aria-pressed",
      "false",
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
    await page.getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ }).click();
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
    await expect(page.getByRole("status")).toContainText("הועתק ללוח עם מראה מקום");

    const copied = await page.evaluate(() => navigator.clipboard.readText());
    expect(copied).toContain("— שם משמואל");
    expect(copied).toContain(firstMaamar.title.header_he);
    expect(copied).toContain(`/maamar/${FIRST_MAAMAR_ID}/2`);

    // Text selection floating toolbar & highlight creation + deletion
    const snippet = "הָיוּ הַבְּרוּאִים נִמְתָּחִין וְהוֹלְכִין";
    await selectSubstringInLocator(page, seg2.locator("p").first(), snippet);

    const selToolbar = page.getByRole("toolbar", { name: "פעולות טקסט נבחר" });
    await expect(selToolbar).toBeVisible();
    await expect(selToolbar.getByRole("button", { name: /העתק עם מקור/ })).toBeVisible();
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

    await page.getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ }).click();
    const hub = page.getByRole("dialog", { name: /הלימוד שלי/ });
    await expect(hub).toBeVisible();

    // Learned Progress tab
    await hub.getByRole("tab", { name: /מעקב לימוד \(1\// }).click();
    await expect(hub.getByText(/^1 \/ \d+ \(/)).toBeVisible();
    await expect(
      hub.getByRole("link", { name: new RegExp(firstMaamar.title.header_he) }),
    ).toBeVisible();

    // Export JSON backup
    await hub.getByRole("tab", { name: "גיבוי ואופליין" }).click();
    const downloadPromise = page.waitForEvent("download");
    await hub.getByRole("button", { name: "ייצוא JSON" }).click();
    const download = await downloadPromise;

    const exportPath = path.join(testInfo.outputDir, "study-backup.json");
    await download.saveAs(exportPath);
    const parsed = JSON.parse(fs.readFileSync(exportPath, "utf-8")) as StudyExport;
    expect(parsed.version).toBe(1);
    expect(parsed.learned).toContain(FIRST_MAAMAR_ID);
    expect(parsed.bookmarks).toHaveLength(1);
    expect(parsed.notes[`${FIRST_MAAMAR_ID}:2`]?.text).toBe("גיבוי הערה לבדיקה");

    // Import into a brand new clean context
    const cleanContext = await browser.newContext();
    const cleanPage = await cleanContext.newPage();
    await cleanPage.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (r) => r.abort());
    await cleanPage.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(cleanPage, firstMaamar.title.header_he);

    await expect(
      cleanPage
        .getByRole("navigation", { name: "ניווט במאמר" })
        .getByRole("button", { name: "סמן כנלמד" }),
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
        .getByRole("button", { name: "נלמד" }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      cleanPage.getByRole("region", { name: "אות ב׳" }).getByRole("button", { name: "סימניה" }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      cleanPage.getByRole("region", { name: "אות ב׳" }).getByText("גיבוי הערה לבדיקה"),
    ).toBeVisible();

    await cleanContext.close();
  });

  test("tiered offline packs preserve Hebrew Parsha titles in he/en, stream Core Indexes to CacheStorage, and omit monolithic sources.json", async ({
    page,
  }) => {
    // Monolithic /data/indexes/sources.json is excluded (404), while /data/asset_manifest.json is served (200)
    const monoSourcesResp = await page.request.get("/data/indexes/sources.json");
    expect(monoSourcesResp.status()).toBe(404);

    const manifestResp = await page.request.get("/data/asset_manifest.json");
    expect(manifestResp.status()).toBe(200);
    const manifestJson = (await manifestResp.json()) as {
      readonly schema_version: string;
      readonly files: Record<string, { readonly sha256_8: string; readonly size_bytes: number }>;
    };
    expect(manifestJson.schema_version).toBe("1.0.0");
    expect("/data/indexes/sources.json" in manifestJson.files).toBe(false);
    expect("/data/indexes/sources_manifest.json" in manifestJson.files).toBe(true);

    const observedDataRequestUrls: string[] = [];
    page.on("request", (req) => {
      const u = new URL(req.url());
      if (u.pathname.startsWith("/data/")) {
        observedDataRequestUrls.push(`${u.pathname}${u.search}`);
      }
    });

    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const domHashSummary = await page.evaluate(() => {
      const scriptEl = document.getElementById("sm-url-hashes");
      const raw = scriptEl?.textContent ?? "";
      const grouped = raw ? (JSON.parse(raw) as Record<string, Record<string, string>>) : {};
      const fontHref =
        document.querySelector('link[rel="preload"][as="font"]')?.getAttribute("href") ?? "";
      const manifestHref =
        document.querySelector('link[rel="manifest"]')?.getAttribute("href") ?? "";
      const iconHref =
        document.querySelector('link[rel="icon"]')?.getAttribute("href") ?? "";
      return {
        hasScript: scriptEl !== null,
        rootKeys: Object.keys(grouped["/"] ?? {}).sort(),
        dataRootKeys: Object.keys(grouped["/data/"] ?? {}).sort(),
        fontHref,
        manifestHref,
        iconHref,
      };
    });
    expect(domHashSummary.hasScript).toBe(true);
    expect(domHashSummary.rootKeys).toEqual(
      expect.arrayContaining(["favicon.ico", "favicon.svg", "site.webmanifest", "sw.js"]),
    );
    expect(domHashSummary.dataRootKeys).toEqual(
      expect.arrayContaining(["asset_manifest.json", "manifest.json", "themes.json", "toc.json"]),
    );
    expect(domHashSummary.fontHref).toMatch(/^\/fonts\/SBL_Hbrw\.ttf\?v=[0-9a-f]{8}$/);
    expect(domHashSummary.manifestHref).toMatch(/^\/site\.webmanifest\?v=[0-9a-f]{8}$/);
    expect(domHashSummary.iconHref).toMatch(/^\/favicon\.svg\?v=[0-9a-f]{8}$/);

    await page.getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ }).click();
    const hub = page.getByRole("dialog", { name: /הלימוד שלי/ });
    await expect(hub).toBeVisible();
    await hub.getByRole("tab", { name: "גיבוי ואופליין" }).click();
    await expect(hub.locator('[data-offline-scope="indexes"]')).toContainText(/KB|MB/);
    expect(observedDataRequestUrls.length).toBeGreaterThan(0);
    for (const reqUrl of observedDataRequestUrls) {
      expect(reqUrl).toMatch(/^\/data\/.+\.json\?v=[0-9a-f]{8}$/);
    }

    const indexesBtn = hub.locator('[data-offline-scope="indexes"]');
    const sectionBtn = hub.locator('[data-offline-scope="section"]');
    const fullBtn = hub.locator('[data-offline-scope="full"]');

    await expect(indexesBtn).toContainText("מפתחות בלבד");
    await expect(sectionBtn).toContainText("מדור נוכחי:");
    await expect(sectionBtn).toContainText("פרשת וישב");
    await expect(fullBtn).toContainText("כל הספר");

    // Default scope is Current Section when viewing a discourse
    await expect(sectionBtn).toHaveAttribute("aria-pressed", "true");
    await expect(indexesBtn).toHaveAttribute("aria-pressed", "false");

    // Select Core Indexes and stream to CacheStorage
    await indexesBtn.click();
    await expect(indexesBtn).toHaveAttribute("aria-pressed", "true");
    await expect(sectionBtn).toHaveAttribute("aria-pressed", "false");

    await hub.locator("#btn-cache-offline").click();
    await expect(hub.locator("#offline-cache-status")).toContainText(
      "כל המאמרים נשמרו לקריאה אופליין!",
      { timeout: 15_000 },
    );

    // Switch UI language to English in-place and confirm Parsha title stays in Hebrew
    await page.keyboard.press("l");
    await expect(page.locator("html")).toHaveAttribute("data-ui-lang", "en");
    const enHub = page.getByRole("dialog", { name: /My Study/ });
    await expect(enHub.locator('[data-offline-scope="indexes"]')).toContainText("Core Indexes");
    await expect(enHub.locator('[data-offline-scope="section"]')).toContainText("Current Section:");
    await expect(enHub.locator('[data-offline-scope="section"]')).toContainText("פרשת וישב");
    await expect(enHub.locator('[data-offline-scope="full"]')).toContainText("Full Sefer");

    await enHub.getByRole("button", { name: "Close" }).click();

    // Verify Source Index (/sources) loads cleanly from shards without /data/indexes/sources.json
    await page.goto("/sources");
    await expect(page.getByRole("heading", { level: 2, name: /Source Index|מפתח מראי מקומות/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: "בראשית" }).first()).toBeVisible();
  });
});
