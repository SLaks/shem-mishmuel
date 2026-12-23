import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";
import { FIRST_MAAMAR_ID, loadMaamar } from "./corpus.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);

test.describe("Bilingual Localization (עב | EN) & BiDi Isolation", () => {
  test("switches UI labels to English and back via button and L shortcut, persists across reload, and isolates LTR UI vs RTL Makor", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const prefsBtn = page.getByRole("button", {
      name: /הגדרות תצוגה|Display, Typeface/,
    });
    await prefsBtn.click();
    const enBtn = page.getByRole("button", { name: "EN", exact: true });
    const heBtn = page.getByRole("button", { name: "עב", exact: true });
    await expect(heBtn).toHaveAttribute("aria-pressed", "true");
    await expect(enBtn).toHaveAttribute("aria-pressed", "false");

    await enBtn.click();
    await expect(enBtn).toHaveAttribute("aria-pressed", "true");
    await expect(heBtn).toHaveAttribute("aria-pressed", "false");
    await expect(page).toHaveTitle(/Shem MiShmuel$/);
    await page.keyboard.press("Escape");

    const nav = page.getByRole("navigation", { name: "Primary navigation" });
    await expect(nav.getByRole("link", { name: /Sefer Reader/ })).toBeVisible();
    await expect(nav.getByRole("link", { name: /Topics & Questions/ })).toBeVisible();
    await expect(nav.getByRole("link", { name: /Source Index/ })).toBeVisible();
    await expect(nav.getByRole("link", { name: /Thematic Pathways/ })).toBeVisible();

    await expect(page.getByRole("link", { name: /Clean Page/ })).toBeVisible();
    await expect(page.getByRole("link", { name: /Beit Midrash/ })).toBeVisible();
    await expect(page.getByRole("link", { name: "Kinyan Mode" })).toBeVisible();

    await expect(
      page.getByRole("region", { name: "Discourse Introduction & Route Map (Mavo)" }),
    ).toBeVisible();
    await expect(page.getByRole("region", { name: "Citations & Marei Mekomos" })).toBeVisible();
    await expect(
      page.getByRole("region", {
        name: "Chassidic, Parshanut & Lomdus Parallels (Iyunim)",
      }),
    ).toBeVisible();

    // Real CSS BiDi isolation: English UI is LTR while Hebrew Sefer text remains RTL
    const navTabDir = await nav
      .getByRole("link", { name: /Sefer Reader/ })
      .evaluate((el) => getComputedStyle(el).direction);
    expect(navTabDir).toBe("ltr");

    // Source names and ToC year/parsha names stay in Hebrew even when UI language is English
    const toc = page.getByRole("complementary", { name: "Table of Contents" });
    await expect(toc.getByText("פרשת וישב").first()).toBeVisible();
    await expect(toc.getByText("Parshas Vayeshev")).toHaveCount(0);
    await toc.locator(".toc-section-header").first().click();
    await expect(toc.getByText('Year תער"א').first()).toBeVisible();
    await expect(toc.getByText("Year 5671")).toHaveCount(0);

    // Top bar displays logo, subtitle hierarchy, GitHub link, uniform non-wrapping toolbar, and current Hebrew year/title
    await expect(page.locator(".brand-logo-svg")).toBeVisible();
    await expect(page.locator(".brand-sub")).toBeVisible();
    const ghLink = page.locator("#btn-github-link");
    await expect(ghLink).toBeVisible();
    await expect(ghLink).toHaveAttribute("href", "https://github.com/SLaks/shem-mishmuel");
    const trustPill = page.locator("#btn-audit-modal");
    await expect(trustPill).toBeVisible();
    await expect(trustPill).toContainText(/verified/i);
    const checkHeaderFit = async (): Promise<void> => {
      const res = assertDefined(
        await page.locator("header.top-bar .top-bar-inner").evaluate((inner) => {
          const brand = inner.querySelector(".brand-group");
          const navEl = inner.querySelector(".main-tabs");
          const bar = inner.querySelector("#toolbar-actions");
          if (!brand || !navEl || !bar) return null;
          const br = brand.getBoundingClientRect();
          const nr = navEl.getBoundingClientRect();
          const tr = bar.getBoundingClientRect();
          const controls = Array.from(bar.querySelectorAll("button, a")).filter((el) => {
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
          });
          const heights = controls.map((c) => Math.round(c.getBoundingClientRect().height));
          const firstH = heights[0] ?? 0;
          const allSameHeight = heights.every((h) => Math.abs(h - firstH) <= 1);
          const navOverlapsBar = Math.min(nr.right, tr.right) - Math.max(nr.left, tr.left) > 1;
          const navOverlapsBrand = Math.min(nr.right, br.right) - Math.max(nr.left, br.left) > 1;
          let childOverflow = false;
          for (const c of controls) {
            const cr = c.getBoundingClientRect();
            for (const ch of c.children) {
              const chr = ch.getBoundingClientRect();
              if (chr.width === 0 || chr.height === 0) continue;
              if (
                chr.left < cr.left - 1 ||
                chr.right > cr.right + 1 ||
                chr.bottom > cr.bottom + 1
              ) {
                childOverflow = true;
              }
            }
          }
          return { allSameHeight, heights, navOverlapsBar, navOverlapsBrand, childOverflow };
        }),
        "headerFitResult",
      );
      expect(res.allSameHeight).toBe(true);
      expect(res.navOverlapsBar).toBe(false);
      expect(res.navOverlapsBrand).toBe(false);
      expect(res.childOverflow).toBe(false);
    };
    await checkHeaderFit();
    for (const width of [1024, 1150, 1280, 1440]) {
      await page.setViewportSize({ width, height: 800 });
      await checkHeaderFit();
    }
    await page.setViewportSize({ width: 1280, height: 720 });
    const topBarPiece = page.locator(".topbar-current-piece");
    const progressBar = page.locator("#reading-progress-bar");
    await expect(topBarPiece).toBeVisible();
    await expect(topBarPiece).toContainText(firstMaamar.title.header_he);

    // Header navigation tab positions stay pixel-consistent between Reader and other main tabs
    const getMainTabBoxes = (): Promise<{ x: number; y: number; w: number; h: number }[]> =>
      page.locator(".main-tabs .main-tab").evaluateAll((els) =>
        els.map((el) => {
          const r = el.getBoundingClientRect();
          return {
            x: Math.round(r.x),
            y: Math.round(r.y),
            w: Math.round(r.width),
            h: Math.round(r.height),
          };
        }),
      );
    const readerTabBoxes = await getMainTabBoxes();
    for (const tabRoute of ["/topics", "/sources", "/themes"]) {
      await page.goto(tabRoute);
      await expect(page.locator(".main-tabs .main-tab").first()).toBeVisible();
      const otherTabBoxes = await getMainTabBoxes();
      expect(otherTabBoxes).toEqual(readerTabBoxes);
    }
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    const topBarH = await page
      .locator("header.top-bar")
      .evaluate((el) => el.getBoundingClientRect().height);
    await page.evaluate(() => {
      window.scrollTo(0, 500);
    });
    await expect(page.locator("header.top-bar")).toHaveAttribute("data-scroll-hidden", "true");
    await expect
      .poll(() => progressBar.evaluate((el) => el.getBoundingClientRect().top))
      .toBeLessThanOrEqual(2);
    await page.evaluate(() => {
      window.scrollTo(0, 350);
    });
    await expect(page.locator("header.top-bar")).not.toHaveAttribute("data-scroll-hidden", "true");
    await expect
      .poll(() => progressBar.evaluate((el) => el.getBoundingClientRect().top))
      .toBeGreaterThanOrEqual(topBarH - 2);
    // Focus inside hidden top bar reveals it immediately
    await page.evaluate(() => {
      window.scrollTo(0, 550);
    });
    await expect(page.locator("header.top-bar")).toHaveAttribute("data-scroll-hidden", "true");
    await page.locator("#btn-open-search").focus();
    await expect(page.locator("header.top-bar")).not.toHaveAttribute("data-scroll-hidden", "true");
    await page.evaluate(() => {
      window.scrollTo(0, 0);
    });

    const hearot = page.getByRole("region", { name: "Citations & Marei Mekomos" });
    await expect(hearot.getByText("בראשית ב׳:א׳").first()).toBeVisible();
    await expect(hearot.getByText(/Genesis|Bereshit|Bereishit/i)).toHaveCount(0);

    const makorDir = await page
      .getByRole("region", { name: "Segment 2" })
      .locator("p")
      .first()
      .evaluate((el) => getComputedStyle(el).direction);
    expect(makorDir).toBe("rtl");

    // Persistence across reload
    await page.reload();
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(page.getByRole("link", { name: /Beit Midrash/ })).toBeVisible();
    await prefsBtn.click();
    await expect(page.getByRole("button", { name: "EN", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await page.keyboard.press("Escape");

    // Toggle back to Hebrew via L shortcut
    await page.keyboard.press("l");
    await expect(page.getByRole("link", { name: /בית מדרש/ })).toBeVisible();
    await prefsBtn.click();
    await expect(heBtn).toHaveAttribute("aria-pressed", "true");
  });

  test("re-renders open drawers, Study Hub modal, and Display Prefs popover in-place when switching language", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?footnote=1`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    await expect(
      page.getByRole("dialog", { name: /עיין בפנים: בראשית ב׳:א׳/ }),
    ).toBeVisible();

    await page.keyboard.press("l");
    await expect(
      page.getByRole("dialog", { name: /Primary Source: בראשית ב׳:א׳/ }),
    ).toBeVisible();

    await page
      .getByRole("dialog", { name: /Primary Source: בראשית ב׳:א׳/ })
      .getByRole("button", { name: "Close" })
      .click();

    // Switch back to Hebrew, open Study Hub modal, then press L -> stays Study Hub in English!
    await page.keyboard.press("l");
    await page.getByRole("button", { name: /סימניות, הערות אישיות ומעקב לימוד/ }).click();
    await expect(
      page.getByRole("dialog", { name: /הלימוד שלי — סימניות, הערות ומעקב/ }),
    ).toBeVisible();

    await page.keyboard.press("l");
    await expect(
      page.getByRole("dialog", {
        name: "My Study — Bookmarks, Notes & Progress",
      }),
    ).toBeVisible();
    await page
      .getByRole("dialog", {
        name: "My Study — Bookmarks, Notes & Progress",
      })
      .getByRole("button", { name: "Close" })
      .click();

    // Open Display Prefs popover and toggle language -> stays Display Prefs in Hebrew
    await page
      .getByRole("button", {
        name: "Display, Typeface, Abbreviations & Density",
      })
      .click();
    const prefsDialogEn = page.getByRole("dialog", {
      name: /Display, Typeface/,
    });
    await expect(prefsDialogEn).toBeVisible();
    await expect(prefsDialogEn.getByText("Color Theme")).toBeVisible();

    await page.keyboard.press("l");
    const prefsDialogHe = page.getByRole("dialog", {
      name: /הגדרות תצוגה/,
    });
    await expect(prefsDialogHe).toBeVisible();
    await expect(prefsDialogHe.getByText("ערכת צבעים")).toBeVisible();
  });
});
