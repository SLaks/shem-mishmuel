import { test, expect, waitForReaderReady } from "./fixtures.js";
import {
  FIRST_MAAMAR_ID,
  RICH_MAAMAR_ID,
  EXT_PROVIDER_MAAMAR_ID,
  VAGUE_ATTR_MAAMAR_ID,
  loadMaamar,
} from "./corpus.js";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);
const extMaamar = loadMaamar(EXT_PROVIDER_MAAMAR_ID);
const vagueMaamar = loadMaamar(VAGUE_ATTR_MAAMAR_ID);

test.describe("Citation, Parallel & Blind Audit Drawers", () => {
  test("opens verified Sefaria citation drawer, steps citations via buttons & [/], and closes via button/backdrop/Escape", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    await seg2.getByRole("link", { name: "1", exact: true }).click();
    await expect(page).toHaveURL(/footnote=1/);

    const drawer = page.getByRole("dialog", { name: /עיין בפנים: בראשית ב׳:א׳/ });
    await expect(drawer).toBeVisible({ timeout: 15_000 });
    await expect(
      drawer.getByText(firstMaamar.citations[0].canonical_excerpt_he)
    ).toBeVisible();
    await expect(
      drawer.getByText(/לשון הציטוט בשם משמואל/)
    ).toBeVisible();
    await expect(
      drawer.getByText(/דיוק מילולי: ”ויכלו מלשון התכללות“/)
    ).toBeVisible();
    await expect(
      drawer.getByRole("link", { name: "פתח את הפרק המלא בספריא ↗" })
    ).toHaveAttribute("target", "_blank");
    await expect(drawer.getByText("מקור ורישיון:")).toBeVisible();
    await expect(
      drawer.getByText(/קבלה מאת סוכן האימות חסר-ההקשר/)
    ).toBeVisible();

    const activeDrawer = page.getByRole("dialog", { name: /עיין בפנים:/ });

    // Next citation button -> footnote=2
    await activeDrawer.getByRole("button", { name: "מראה מקום הבא" }).click();
    await expect(page).toHaveURL(/footnote=2/);
    await expect(activeDrawer).toBeVisible();

    // Previous citation button -> back to footnote=1
    await activeDrawer.getByRole("button", { name: "מראה מקום קודם" }).click();
    await expect(page).toHaveURL(/footnote=1/);

    // Keyboard [ wraps/steps and ] steps forward
    await page.keyboard.press("]");
    await expect(page).toHaveURL(/footnote=2/);
    await page.keyboard.press("[");
    await expect(page).toHaveURL(/footnote=1/);

    // Close via close button
    await activeDrawer.getByRole("button", { name: "סגור" }).click();
    await expect(activeDrawer).toBeHidden();
    await expect(page).not.toHaveURL(/footnote=/);

    // Reopen from He'arot list and close via Escape
    await page
      .getByRole("region", { name: "הערות ומראי מקומות" })
      .getByRole("link")
      .first()
      .click();
    await expect(activeDrawer).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(activeDrawer).toBeHidden();
    await expect(page).not.toHaveURL(/footnote=/);
  });

  test("renders non-Sefaria Otzaria citation attribution and link", async ({
    page,
  }) => {
    await page.goto(`/maamar/${EXT_PROVIDER_MAAMAR_ID}`);
    await waitForReaderReady(page, extMaamar.title.header_he);

    const hearot = page.getByRole("region", { name: "הערות ומראי מקומות" });
    await hearot.getByRole("link", { name: /זוהר חדש.*אוצריא/ }).click();

    const drawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(drawer).toBeVisible({ timeout: 15_000 });
    await expect(drawer.getByText("אוצריא").first()).toBeVisible();
    await expect(
      drawer.getByRole("link", { name: "פתח את המקור ב-אוצריא ↗" })
    ).toBeVisible();
    await expect(drawer.getByText("מקור ורישיון:")).toBeVisible();
  });

  test("renders dedicated Unavailable Source drawer with catalog metadata and search links", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const hearot = page.getByRole("region", { name: "הערות ומראי מקומות" });
    await expect(hearot.getByText("○ טקסט אינו זמין").first()).toBeVisible();

    await hearot.getByRole("link", { name: /4\..*מהר"ל מפראג/ }).click();
    await expect(page).toHaveURL(/footnote=4/);

    const drawer = page.getByRole("dialog", {
      name: /מקור חסר טקסט מלא: מהר"ל מפראג/,
    });
    await expect(drawer).toBeVisible({ timeout: 15_000 });
    await expect(
      drawer.getByText("טקסט המקור המלא אינו זמין כעת")
    ).toBeVisible();
    await expect(drawer.getByText(/ההקשר בשם משמואל/)).toBeVisible();
    await expect(
      drawer.getByText("פרטי זיהוי וקיטלוג של המקור החסר")
    ).toBeVisible();
    await expect(drawer.getByText("מזהה לתיקון (Catalog ID):")).toBeVisible();
    await expect(drawer.getByText("מאגרים שנבדקו אוטומטית:")).toBeVisible();
    await expect(
      drawer.getByRole("link", { name: /חפש בספריא/ })
    ).toBeVisible();
    await expect(
      drawer.getByRole("link", { name: /חפש בוויקיטקסט/ })
    ).toBeVisible();
    await expect(
      drawer.getByRole("link", { name: /חפש בהיברובוקס/ })
    ).toBeVisible();
  });

  test("navigates multi-hop citation chains inside drawer and displays vague attribution notes", async ({
    page,
  }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}?footnote=16`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const drawer16 = page.getByRole("dialog", {
      name: /עיין בפנים: בראשית רבה פ״ד:ז׳/,
    });
    await expect(drawer16).toBeVisible();
    await expect(drawer16.getByText("מובא דרך:")).toBeVisible();

    // Click interactive cited_via chip -> jumps to footnote 18
    await drawer16
      .getByRole("link", { name: /מתנות כהונה על בראשית רבה/ })
      .click();
    await expect(page).toHaveURL(/footnote=18/);

    const drawer18 = page.getByRole("dialog", {
      name: /עיין בפנים: מתנות כהונה על בראשית רבה/,
    });
    await expect(drawer18).toBeVisible();
    await expect(drawer18.getByText("מקורות פנימיים בקישור זה:")).toBeVisible();
    await expect(
      drawer18.getByRole("link", { name: "בראשית רבה פ״ד:ז׳" })
    ).toBeVisible();

    // Vague attribution note on chanukah-5685-01 citation #6
    await page.goto(`/maamar/${VAGUE_ATTR_MAAMAR_ID}?footnote=6`);
    await waitForReaderReady(page, vagueMaamar.title.header_he);
    const vagueDrawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(vagueDrawer).toBeVisible();
    await expect(vagueDrawer.getByText("זיהוי המקור:")).toBeVisible();
    await expect(
      vagueDrawer.getByText(vagueMaamar.citations[5].attribution_note_he)
    ).toBeVisible();
  });

  test("filters Tier 1 Iyunim by stream, opens Audit & Tier 2 Ayen Od drawers without citation arrows, and supports side-by-side docking", async ({
    page,
  }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const iyunim = page.getByRole("region", {
      name: "עיונים והשוואות בספרי החסידות, המפרשים והלמדנות",
    });
    await expect(
      iyunim.getByText("שלשלת המסירה (שורש ← אבני נזר ← שם משמואל)")
    ).toBeVisible();

    // Stream filtering
    const allFilter = iyunim.getByRole("button", { name: "הכל (3)" });
    const kotzkFilter = iyunim.getByRole("button", {
      name: "קוצק – גור – פשיסחא",
    });
    const sefatEmetCardText = "שפת אמת, בראשית, וישב ו׳:ה׳";
    const reishitChochmahCardText = "ראשית חכמה י״ג:מ״ג";

    await expect(allFilter).toHaveAttribute("aria-pressed", "true");
    await expect(iyunim.getByText(sefatEmetCardText)).toBeVisible();
    await expect(iyunim.getByText(reishitChochmahCardText)).toBeVisible();

    await kotzkFilter.click();
    await expect(kotzkFilter).toHaveAttribute("aria-pressed", "true");
    await expect(allFilter).toHaveAttribute("aria-pressed", "false");
    await expect(iyunim.getByText(sefatEmetCardText)).toBeVisible();
    await expect(iyunim.getByText(reishitChochmahCardText)).toBeHidden();

    await allFilter.click();
    await expect(iyunim.getByText(reishitChochmahCardText)).toBeVisible();

    // Open Blind Audit Drawer -> prev/next citation arrows hidden
    await iyunim.getByRole("link", { name: /✓ דו״ח משגיח עיוור/ }).first().click();
    const auditDrawer = page.getByRole("dialog", {
      name: "דו״ח אימות עיוור (Context-Free Mashgiach)",
    });
    await expect(auditDrawer).toBeVisible();
    await expect(page).toHaveURL(/audit=/);
    await expect(
      auditDrawer.getByRole("button", { name: "מראה מקום הבא" })
    ).toBeHidden();
    await expect(
      auditDrawer.getByRole("button", { name: "מראה מקום קודם" })
    ).toBeHidden();
    await expect(auditDrawer.getByText("ניקוד המשגיח העיוור:")).toBeVisible();
    await auditDrawer.getByRole("button", { name: "סגור" }).click();
    await expect(auditDrawer).toBeHidden();

    // Open Tier 2 Ayen Od pill -> Parallel drawer with citation arrows hidden
    const seg7 = page.getByRole("region", { name: "אות ז׳" });
    await seg7.getByRole("link", { name: /שם משמואל, משפטים/ }).click();
    const parDrawer = page.getByRole("dialog", {
      name: /עיין עוד והשוואה:/,
    });
    await expect(parDrawer).toBeVisible();
    await expect(page).toHaveURL(/parallel=/);
    await expect(
      parDrawer.getByRole("button", { name: "מראה מקום הבא" })
    ).toBeHidden();
    await parDrawer.getByRole("button", { name: "סגור" }).click();

    // Open verified citation drawer (#2: בראשית רבה פ״ד:י״ח) and dock side-by-side on desktop (1440x900)
    await page
      .getByRole("region", { name: "אות ב׳" })
      .getByRole("link", { name: "2", exact: true })
      .click();
    const citDrawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(citDrawer).toBeVisible();

    const dockBtn = citDrawer.getByRole("button", { name: "הצמד חלונית לצד הדף" });
    await dockBtn.click();
    await expect(dockBtn).toHaveAttribute("aria-pressed", "true");

    // Clicking a reader control while docked does NOT dismiss the drawer
    await page.getByRole("button", { name: "ניקוד" }).click();
    await expect(citDrawer).toBeVisible();

    // Docked state persists across reload
    await page.reload();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(citDrawer).toBeVisible();
    await expect(dockBtn).toHaveAttribute("aria-pressed", "true");

    // Internal cross-sefer navigation inside Iyunim
    await dockBtn.click();
    await citDrawer.getByRole("button", { name: "סגור" }).click();
    await iyunim
      .getByRole("link", { name: "פתח מאמר זה בשם משמואל ←" })
      .click();
    await expect(page).toHaveURL(/\/maamar\/vayeshev-5681-01$/);
  });
});
