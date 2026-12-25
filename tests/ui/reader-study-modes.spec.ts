import { HAS_NIKUD_RE, assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";
import { FIRST_MAAMAR_ID, RICH_MAAMAR_ID, SECOND_MAAMAR_ID, loadMaamar } from "./corpus.ts";
import { normalizeExternalUrl } from "../../web/src/utils/format.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const secondMaamar = loadMaamar(SECOND_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);

test.describe("Reader Anatomy, 4-Mode Nikud/Punctuation & Study Modes", () => {
  test("renders Mavo route-map, Halacha-Chassidus bridge, and toggles Kushya highlight", async ({
    page,
  }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const mavo = page.getByRole("region", { name: "מבוא למאמר ומפת המהלך" });
    await expect(mavo).toBeVisible();
    const richMavo = assertDefined(richMaamar.mavo, "richMaamar.mavo");
    const coreYesod = assertDefined(richMavo.core_yesod, "richMavo.core_yesod");
    const bridgeTopicHe = assertDefined(
      coreYesod.halacha_to_chassidus_bridge?.halachic_topic_he,
      "halacha_to_chassidus_bridge.halachic_topic_he",
    );
    const avodahHe = assertDefined(richMavo.avodah_takeaway_he, "richMavo.avodah_takeaway_he");
    const openingUrl = assertDefined(
      richMavo.opening_anchor?.sefaria_url,
      "richMavo.opening_anchor.sefaria_url",
    );

    await expect(mavo.getByText(richMavo.summary_he)).toBeVisible();
    await expect(mavo.getByText(coreYesod.statement_he)).toBeVisible();
    await expect(mavo.getByText(bridgeTopicHe)).toBeVisible();
    await expect(mavo.getByText(avodahHe)).toBeVisible();

    const openingLink = mavo.getByRole("link", { name: /מקור הפתיחה:/ });
    await expect(openingLink).toHaveAttribute("target", "_blank");
    await expect(openingLink).toHaveAttribute("href", normalizeExternalUrl(openingUrl));

    const k1Card = mavo.getByRole("link", { name: /קושיא א׳/ });
    await k1Card.click();
    await expect(page).toHaveURL(/kushya=k1/);
    await expect(k1Card).toHaveAttribute("aria-current", "true");

    await k1Card.click();
    await expect(page).not.toHaveURL(/kushya=/);
    await expect(k1Card).not.toHaveAttribute("aria-current", "true");
  });

  test("switches across all 4 Nikud x Punctuation modes and persists via reload", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    const prefsBtn = page.getByRole("button", { name: /הגדרות תצוגה/ });
    const nikudBtn = page.getByRole("button", { name: "ניקוד" });
    const punctBtn = page.getByRole("button", { name: "פיסוק" });

    // Default ON / ON: open Display Prefs, has nikud and sub-segments
    await prefsBtn.click();
    await expect(nikudBtn).toHaveAttribute("aria-pressed", "true");
    await expect(punctBtn).toHaveAttribute("aria-pressed", "true");
    await expect(seg2.locator(".sub-segment-block")).toHaveCount(3);
    await expect(seg2.getByText(HAS_NIKUD_RE).first()).toBeVisible();

    // Nikud OFF (via button)
    await nikudBtn.click();
    await expect(nikudBtn).toHaveAttribute("aria-pressed", "false");
    const sub1TextNoNikud = await seg2.locator("p").first().innerText();
    expect(HAS_NIKUD_RE.test(sub1TextNoNikud)).toBe(false);

    // Punctuation OFF (via button): sub-segments merge into single paragraph
    await punctBtn.click();
    await expect(punctBtn).toHaveAttribute("aria-pressed", "false");
    await expect(seg2.locator(".sub-segment-block")).toHaveCount(0);
    const mergedNoNikud = await seg2.locator("p").first().innerText();
    expect(HAS_NIKUD_RE.test(mergedNoNikud)).toBe(false);

    // Reload preserves OFF / OFF
    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await prefsBtn.click();
    await expect(nikudBtn).toHaveAttribute("aria-pressed", "false");
    await expect(punctBtn).toHaveAttribute("aria-pressed", "false");
    await expect(seg2.locator(".sub-segment-block")).toHaveCount(0);
    await page.keyboard.press("Escape");

    // Keyboard shortcuts N and P restore ON / ON
    await page.keyboard.press("n");
    const mergedWithNikud = await seg2.locator("p").first().innerText();
    expect(HAS_NIKUD_RE.test(mergedWithNikud)).toBe(true);

    await page.keyboard.press("p");
    await expect(seg2.locator(".sub-segment-block")).toHaveCount(3);
    await prefsBtn.click();
    await expect(nikudBtn).toHaveAttribute("aria-pressed", "true");
    await expect(punctBtn).toHaveAttribute("aria-pressed", "true");
  });

  test("switches across 5-Level Reading Lens stops (including Clean Page) and Kinyan study mode with progressive reveals", async ({
    page,
  }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const article = page.getByRole("main").getByRole("article");
    const seg2 = article.getByRole("region", { name: "אות ב׳" });
    const seg3 = article.getByRole("region", { name: "אות ג׳" });
    const seg2Step = assertDefined(richMaamar.segments[1]?.step_he, "seg2Step");
    const seg3Step = assertDefined(
      richMaamar.segments[2]?.editorial?.sub_segments?.[0]?.step_he,
      "seg3Step",
    );
    const richMavoSummary = assertDefined(richMaamar.mavo?.summary_he, "richMavoSummary");
    const seg2KinyanPrompt = assertDefined(
      richMaamar.segments[1]?.kinyan_prompt_he,
      "seg2KinyanPrompt",
    );

    // Default Beit Midrash lens (3): inline step_he subheadings & inline term-gloss spans visible
    await expect(seg2.getByText(seg2Step)).toBeVisible();
    await expect(seg2.locator(".term-gloss").first()).toBeVisible();

    // Switch to 0: Clean Page (דף נקי)
    await page.getByRole("link", { name: /דף נקי/ }).click();
    await expect(page).toHaveURL(/lens=0/);
    await expect(seg2.getByText(seg2Step)).toBeHidden();

    // Reveal step subheading on segment 2
    await seg2.getByRole("button", { name: "הצג כותרת צד וביאור מונחים" }).click();
    await expect(page).toHaveURL(/revealed=2/);
    await expect(seg2.getByText(seg2Step)).toBeVisible();

    // Reload preserves revealed segment 2 in Clean Page lens (and legacy ?mode=pure maps to lens=0)
    await page.reload();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(seg2.getByText(seg2Step)).toBeVisible();
    await expect(seg3.getByText(seg3Step)).toBeHidden();

    await page.goto(`/maamar/${RICH_MAAMAR_ID}?mode=pure`);
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(seg2.getByText(seg2Step)).toBeHidden();

    // Switch to Kinyan mode
    await page.getByRole("link", { name: "מצב קנין (יגיעה)" }).click();
    await expect(page).toHaveURL(/mode=kinyan/);
    await expect(article.getByText("מצב קנין פעיל:")).toBeVisible();
    await expect(article.getByText(richMavoSummary)).toBeHidden();
    await expect(seg2.getByText(seg2KinyanPrompt)).toBeVisible();
    await expect(seg2.getByText(seg2Step)).toBeHidden();

    // Reveal Mavo
    await article.getByRole("button", { name: "גלה את מפת הקושיות והיסוד" }).click();
    await expect(page).toHaveURL(/revealed=mavo/);
    await expect(article.getByText(richMavoSummary)).toBeVisible();

    // Reveal segment 2 via button
    await seg2.getByRole("button", { name: "חשוף הדרכת הצד" }).click();
    await expect(page).toHaveURL(/revealed=mavo%2C2|revealed=mavo,2/);
    await expect(seg2.getByText(seg2Step)).toBeVisible();

    // Reveal next body segment via V keyboard shortcut
    await page.keyboard.press("v");
    await expect(seg3.getByText(seg3Step)).toBeVisible();

    // Reveal All & Reset toolbar buttons
    await article.getByRole("button", { name: "חשוף הכל" }).click();
    const lastSegStep = assertDefined(
      richMaamar.segments[richMaamar.segments.length - 1]?.step_he,
      "lastSegStep",
    );
    await expect(article.getByText(lastSegStep)).toBeVisible();

    await article.getByRole("button", { name: "אפס" }).click();
    await expect(page).not.toHaveURL(/revealed=/);
    await expect(article.getByText("מצב קנין פעיל:")).toBeVisible();
    await expect(seg2.getByText(seg2Step)).toBeHidden();
  });

  test("mini-outline, learned tracking, footer prev/next, sibling badge, and theme chip navigation work", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const miniOutline = page.getByRole("navigation", { name: "ניווט במאמר" });
    await expect(miniOutline).toBeVisible();

    // Chapter sibling badge
    await expect(
      page.getByRole("main").getByRole("article").getByText(/מאמר א׳ מתוך ח׳ בפרק/),
    ).toBeVisible();

    // Mark as learned, verify ToC badge and reload persistence
    const learnedBtn = miniOutline.getByRole("button", { name: "סמן כנלמד" });
    await learnedBtn.click();
    await expect(miniOutline.getByRole("button", { name: "נלמד" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    await toc.getByRole("button", { name: /פרשת וישב/ }).click();
    await toc.locator(".toc-section-block").first().locator(".toc-year-toggle").first().click();
    await expect(toc.getByTitle("נלמד")).toBeVisible();

    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(
      page.getByRole("navigation", { name: "ניווט במאמר" }).getByRole("button", { name: "נלמד" }),
    ).toHaveAttribute("aria-pressed", "true");

    // Mini-outline pills scroll/click cleanly
    await page
      .getByRole("navigation", { name: "ניווט במאמר" })
      .getByRole("button", { name: "עיונים" })
      .click();

    // Footer Next link -> second maamar, then Shift+ArrowRight -> back to first
    await page
      .getByRole("main")
      .getByRole("article")
      .getByRole("link", { name: /המאמר הבא:/ })
      .click();
    await waitForReaderReady(page, secondMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${SECOND_MAAMAR_ID}$`));

    await page.keyboard.press("Shift+ArrowRight");
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${FIRST_MAAMAR_ID}$`));

    // Shift+ArrowLeft advances to next maamar
    await page.keyboard.press("Shift+ArrowLeft");
    await waitForReaderReady(page, secondMaamar.title.header_he);
    await expect(page).toHaveURL(new RegExp(`/maamar/${SECOND_MAAMAR_ID}$`));

    // Navigate back to first and click Related Theme chip -> Themes view
    await page.keyboard.press("Shift+ArrowRight");
    await waitForReaderReady(page, firstMaamar.title.header_he);
    const firstThemeId = assertDefined(
      firstMaamar.theme_memberships?.[0]?.theme_id,
      "firstMaamar.theme_memberships[0].theme_id",
    );
    await page
      .getByRole("main")
      .getByRole("article")
      .locator('a[href*="/themes/"]')
      .first()
      .click();
    await expect(page).toHaveURL(new RegExp(`/themes/${firstThemeId}$`));
  });
});
