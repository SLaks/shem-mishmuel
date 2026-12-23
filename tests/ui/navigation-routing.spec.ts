import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";
import {
  FIRST_MAAMAR_ID,
  FIRST_THEME,
  MANIFEST_TOTAL_MAAMARIM,
  MANIFEST_TOTAL_VERIFIED_LINKS,
  RICH_MAAMAR_ID,
  loadMaamar,
} from "./corpus.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);

test.describe("Navigation & Path Routing", () => {
  test("cold load at / renders first discourse, trust pill summary, and active nav tab", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    await expect(page).toHaveTitle(new RegExp(firstMaamar.title.header_he));

    const nav = page.getByRole("navigation", { name: "ניווט ראשי" });
    await expect(nav.getByRole("link", { name: /עיון בספר/ })).toHaveAttribute(
      "aria-current",
      "page",
    );

    const trustLink = page.getByRole("link", {
      name: new RegExp(
        `${MANIFEST_TOTAL_MAAMARIM.toLocaleString("en-US")} מאמרים · ${MANIFEST_TOTAL_VERIFIED_LINKS.toLocaleString("en-US")} קישורים מאומתים`,
      ),
    });
    await expect(trustLink).toBeVisible();
  });

  test("switching across all 4 primary views updates URL, aria-current, and visible view panels", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const nav = page.getByRole("navigation", { name: "ניווט ראשי" });
    const readerTab = nav.getByRole("link", { name: /עיון בספר/ });
    const topicsTab = nav.getByRole("link", { name: /מפתח נושאים וקושיות/ });
    const sourcesTab = nav.getByRole("link", { name: /מפתח מראי מקומות/ });
    const themesTab = nav.getByRole("link", { name: /חבורות ונושאים משותפים/ });

    const topicsHeading = page.getByRole("heading", {
      level: 2,
      name: "מפתח נושאים, מושגי החסידות ומפתח הקושיות",
    });
    const sourcesHeading = page.getByRole("heading", {
      level: 2,
      name: "מפתח מראי מקומות",
    });
    const themesHeading = page.getByRole("heading", {
      level: 2,
      name: "חבורות ונושאים משותפים בספר",
    });
    const readerHeading = page
      .getByRole("main")
      .getByRole("article")
      .getByRole("heading", { level: 2 });

    await topicsTab.click();
    await expect(page).toHaveURL(/\/topics$/);
    await expect(topicsTab).toHaveAttribute("aria-current", "page");
    await expect(topicsHeading).toBeVisible();
    await expect(readerHeading).toBeHidden();
    await expect(sourcesHeading).toBeHidden();
    await expect(themesHeading).toBeHidden();

    await sourcesTab.click();
    await expect(page).toHaveURL(/\/sources$/);
    await expect(sourcesTab).toHaveAttribute("aria-current", "page");
    await expect(sourcesHeading).toBeVisible();
    await expect(topicsHeading).toBeHidden();

    await themesTab.click();
    await expect(page).toHaveURL(/\/themes$/);
    await expect(themesTab).toHaveAttribute("aria-current", "page");
    await expect(themesHeading).toBeVisible();
    await expect(sourcesHeading).toBeHidden();

    // Brand home link returns to Reader
    await page.getByTitle("חזרה לתחילת הספר").click();
    await expect(page).toHaveURL(/\/($|maamar\/)/);
    await expect(readerTab).toHaveAttribute("aria-current", "page");
    await expect(readerHeading).toBeVisible();
    await expect(themesHeading).toBeHidden();
  });

  test("deep links load exact target state on cold visit", async ({ page }) => {
    // 1. Discourse + segment + sub-segment
    await page.goto(`/maamar/${RICH_MAAMAR_ID}/3/2`);
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${RICH_MAAMAR_ID}/3/2$`));
    await expect(page.locator("#seg-3-2")).toBeVisible();
    await expect(page.locator("#seg-3-2")).toHaveClass(/is-active-seg/);

    // 2. Citation drawer deep link
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?footnote=1`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(
      page.getByRole("dialog", { name: /עיין בפנים: בראשית ב׳:א׳/ }),
    ).toBeVisible();

    // 3. Parallel drawer deep link
    const tier2Par = assertDefined(
      (richMaamar.parallels ?? []).find((p) => p.tier === "ayen_od"),
      "tier2Par",
    );
    await page.goto(`/maamar/${RICH_MAAMAR_ID}?parallel=${tier2Par.parallel_id}`);
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(page.getByRole("dialog", { name: /עיין עוד והשוואה:/ })).toBeVisible();

    // 4. Audit drawer deep link
    const tier1Par = assertDefined(
      (richMaamar.parallels ?? []).find((p) => (p.tier ?? "iyun") === "iyun"),
      "tier1Par",
    );
    const tier1AuditId = assertDefined(tier1Par.verification?.audit_id, "tier1AuditId");
    await page.goto(`/maamar/${RICH_MAAMAR_ID}?audit=${tier1AuditId}`);
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(page.getByRole("dialog", { name: /דו״ח אימות עיוור/ })).toBeVisible();

    // 5. Highlighted kushya deep link
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?kushya=k2`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    const k2Link = page.getByRole("link", { name: /קושיא ב׳/ });
    await expect(k2Link).toHaveAttribute("aria-current", "true");

    // 6. Kinyan mode + pre-revealed tokens deep link
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?mode=kinyan&revealed=mavo,2`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(page.getByRole("link", { name: "מצב קנין (יגיעה)" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    const firstYesod = assertDefined(
      firstMaamar.mavo?.core_yesod?.statement_he,
      "firstMaamar.mavo.core_yesod.statement_he",
    );
    await expect(page.getByRole("article").getByText(firstYesod)).toBeVisible();
    const firstSeg2SubStep = assertDefined(
      firstMaamar.segments[1]?.editorial?.sub_segments?.[0]?.step_he,
      "firstMaamar.segments[1].editorial.sub_segments[0].step_he",
    );
    await expect(
      page.getByRole("region", { name: "אות ב׳" }).getByText(firstSeg2SubStep),
    ).toBeVisible();

    // 7. Provenance modal deep link
    await page.goto("/?modal=provenance");
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(
      page.getByRole("dialog", { name: "על המהדורה ומנגנון האימות העיוור" }),
    ).toBeVisible();

    // 8. Secondary view deep links (/topics/questions, /sources/tanach, /themes/<id>)
    await page.goto("/topics/questions");
    await expect(page.getByRole("link", { name: "קושיות וחקירות" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(
      page.getByRole("heading", { name: /מטריצת קושיות חוזרות לאורך השנים/ }),
    ).toBeVisible({ timeout: 15_000 });

    await page.goto("/sources/tanach");
    const tanachPill = page.getByRole("link", { name: 'תנ"ך', exact: true });
    await expect(tanachPill).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { name: "בראשית א׳:ב׳" })).toBeVisible();

    await page.goto(`/themes/${FIRST_THEME.theme_id}`);
    await expect(page.getByRole("link", { name: FIRST_THEME.title_he })).toBeVisible();
  });

  test("canonicalizes legacy hash URLs and falls back cleanly on unknown paths", async ({
    page,
  }) => {
    await page.goto(`/#${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${RICH_MAAMAR_ID}$`));

    await page.goto("/does-not-exist-404");
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${FIRST_MAAMAR_ID}$`));
  });

  test("browser Back/Forward and full page.reload() preserve route, drawer, study mode, and reveals", async ({
    page,
  }) => {
    await page.goto("/");
    await waitForReaderReady(page, firstMaamar.title.header_he);

    // Navigate to Topics, return to Reader, then open rich maamar in Kinyan mode with Mavo revealed and footnote open
    const nav = page.getByRole("navigation", { name: "ניווט ראשי" });
    await nav.getByRole("link", { name: /מפתח נושאים וקושיות/ }).click();
    await expect(page).toHaveURL(/\/topics$/);

    await nav.getByRole("link", { name: /עיון בספר/ }).click();
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    const vayeshevToggle = toc.getByRole("button", { name: /פרשת וישב/ });
    await vayeshevToggle.click();
    await expect(vayeshevToggle).toHaveAttribute("aria-expanded", "true");
    // Expand the year group containing richMaamar (vayeshev-5680-01 -> year 5680 / תר״פ)
    await toc
      .locator(".toc-section-block")
      .first()
      .getByRole("button", { name: /תר״פ|תר"פ/ })
      .click();
    await toc.getByRole("link", { name: new RegExp(richMaamar.title.header_he) }).click();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${RICH_MAAMAR_ID}`));

    await page.getByRole("link", { name: "מצב קנין (יגיעה)" }).click();
    await expect(page).toHaveURL(/mode=kinyan/);
    await page.getByRole("button", { name: "גלה את מפת הקושיות והיסוד" }).click();
    await expect(page).toHaveURL(/revealed=mavo/);

    await page
      .getByRole("region", { name: "הערות ומראי מקומות" })
      .getByRole("link")
      .first()
      .click();
    await expect(page).toHaveURL(/footnote=1/);
    const citDialog = page.getByRole("dialog", {
      name: /עיין בפנים:|מקור חסר טקסט מלא:/,
    });
    await expect(citDialog).toBeVisible();

    // Reload preserves everything
    await page.reload();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(page).toHaveURL(
      new RegExp(`/maamar/${RICH_MAAMAR_ID}.*footnote=1.*mode=kinyan.*revealed=mavo`),
    );
    await expect(citDialog).toBeVisible();
    const richYesod = assertDefined(
      richMaamar.mavo?.core_yesod?.statement_he,
      "richMaamar.mavo.core_yesod.statement_he",
    );
    await expect(page.getByRole("article").getByText(richYesod)).toBeVisible();

    // Back closes footnote drawer, Forward reopens it
    await page.goBack();
    await expect(citDialog).toBeHidden();
    await expect(page).not.toHaveURL(/footnote=/);

    await page.goForward();
    await expect(citDialog).toBeVisible();
    await expect(page).toHaveURL(/footnote=1/);
  });
});
