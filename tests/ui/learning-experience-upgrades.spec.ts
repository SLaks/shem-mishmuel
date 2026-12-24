import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";
import { FIRST_MAAMAR_ID, RICH_MAAMAR_ID, loadMaamar } from "./corpus.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);

function stripNikudAndPunct(s: string | null | undefined): string {
  return (s || "").replace(/[\u0591-\u05C7]/g, "");
}

test.describe("Phase 0 + Phase 1 Learning Experience Upgrades", () => {
  test("5-Level Reading Lens progression, inline step_he subheadings ON by default, and consonant-locked Bold Discourse Pivots", async ({
    page,
  }) => {
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const article = page.getByRole("main").getByRole("article");
    const seg2 = article.getByRole("region", { name: "אות ב׳" });
    const seg2Step = assertDefined(richMaamar.segments[1]?.step_he, "richMaamar.segments[1].step_he");

    // Default lens 3 (Beit Midrash): centered inline step_he subheading ON by default
    await expect(page.getByRole("link", { name: /3\s*בית מדרש|בית מדרש/ })).toHaveAttribute(
      "aria-current",
      "true",
    );
    const inlineSub = seg2.locator(".inline-step-subheading").first();
    await expect(inlineSub).toBeVisible();
    await expect(inlineSub).toContainText(seg2Step);
    await expect(
      article.getByRole("region", {
        name: "עיונים והשוואות בספרי החסידות, המפרשים והלמדנות",
      }),
    ).toBeVisible();

    // Lens 0 (Clean Page): hides Mavo, inline subheadings, Biurim, Hearot, and Iyunim
    await page.getByRole("link", { name: /דף נקי/ }).click();
    await expect(page).toHaveURL(/lens=0/);
    await expect(seg2.locator(".inline-step-subheading")).toHaveCount(0);
    await expect(
      article.getByRole("region", { name: "מבוא למאמר ומפת המהלך" }),
    ).toHaveCount(0);
    await expect(
      article.getByRole("region", { name: "הערות ומראי מקומות" }),
    ).toHaveCount(0);

    // Lens 1 (Biur): restores inline step_he subheadings & Biurim band, keeps Mavo & Tziyunim hidden
    await page.getByRole("link", { name: /1\s*ביאור|^ביאור$/ }).click();
    await expect(page).toHaveURL(/lens=1/);
    await expect(seg2.locator(".inline-step-subheading").first()).toBeVisible();
    await expect(article.getByRole("region", { name: /ביאורי שם משמואל/ })).toBeVisible();
    await expect(
      article.getByRole("region", { name: "הערות ומראי מקומות" }),
    ).toHaveCount(0);

    // Lens 2 (Makor & Tziyun): adds Mavo and Tziyunim band, keeps Iyunim hidden
    await page.getByRole("link", { name: /מקור וציון/ }).click();
    await expect(page).toHaveURL(/lens=2/);
    await expect(
      article.getByRole("region", { name: "מבוא למאמר ומפת המהלך" }),
    ).toBeVisible();
    await expect(article.getByRole("region", { name: "הערות ומראי מקומות" })).toBeVisible();
    await expect(
      article.getByRole("region", {
        name: "עיונים והשוואות בספרי החסידות, המפרשים והלמדנות",
      }),
    ).toHaveCount(0);

    // Lens 4 (Critical): reveals inline [צ״ל ...] typo brackets on chanukah-5675-02
    await page.goto("/maamar/chanukah-5675-02?lens=4");
    const seg3Chan = page.getByRole("region", { name: "אות ג׳" });
    await expect(seg3Chan.getByText("[צ״ל חִיצוֹנִים]")).toBeVisible();

    // DisplayPrefs toggle for inline subheadings & reversible Bold Discourse-Pivots (zero consonant mutation)
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    const seg2First = page.getByRole("region", { name: "אות ב׳" });
    const textBeforePivots = stripNikudAndPunct(
      await seg2First.locator(".makor-passage").first().innerText(),
    );

    await page.getByRole("button", { name: /הגדרות תצוגה/ }).click();
    const prefsDialog = page.getByRole("dialog", { name: /הגדרות תצוגה/ });
    const subheadCb = prefsDialog.getByRole("checkbox", {
      name: /כותרות משנה בין הפסקאות/,
    });
    const pivotCb = prefsDialog.getByRole("checkbox", {
      name: /הדגשת מילות ציר במהלך/,
    });
    await expect(subheadCb).toBeChecked();
    await subheadCb.uncheck();
    await expect(seg2First.locator(".inline-step-subheading")).toHaveCount(0);
    await subheadCb.check();
    await expect(seg2First.locator(".inline-step-subheading").first()).toBeVisible();

    await pivotCb.check();
    const textAfterPivots = stripNikudAndPunct(
      await seg2First.locator(".makor-passage").first().innerText(),
    );
    expect(textAfterPivots).toBe(textBeforePivots);
    await page.keyboard.press("Escape");
  });

  test("2-Tier Biur vs. Tziyun Apparatus, Diyuk Word Diff bidirectional hover, Study Desk sliding pane, and inline popins", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?footnote=6`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    // Both Biurim and Tziyunim bands render distinctly
    const biurimBand = page.getByRole("region", { name: /ביאורי שם משמואל/ });
    const tziyunimBand = page.getByRole("region", { name: "הערות ומראי מקומות" });
    await expect(biurimBand).toBeVisible();
    await expect(tziyunimBand).toBeVisible();
    await expect(
      tziyunimBand.getByText("ציוני שם משמואל — הערות ומראי מקומות"),
    ).toBeVisible();

    // Open CitationSlip supports toggleable Diyuk Word Diff with bidirectional token tethering
    const slip = page.locator("#citation-slip").getByRole("dialog").first();
    await expect(slip).toBeVisible();

    const diyukBtn = slip.getByRole("button", { name: /השוואת לשון/ });
    await expect(diyukBtn).toBeVisible();
    await expect(diyukBtn).toHaveAttribute("aria-expanded", "false");
    await diyukBtn.click();
    await expect(diyukBtn).toHaveAttribute("aria-expanded", "true");

    const diffPanel = slip.locator('[data-diyuk-diff="1"]');
    await expect(diffPanel).toBeVisible();
    const sharedQuoteTok = diffPanel
      .locator('[data-diyuk-side="quote"][data-diyuk-partner]')
      .first();
    await expect(sharedQuoteTok).toBeVisible();
    const partnerIdx = assertDefined(
      await sharedQuoteTok.getAttribute("data-diyuk-partner"),
      "partnerIdx",
    );
    await sharedQuoteTok.hover();
    await expect(
      diffPanel.locator(`[data-diyuk-side="source"][data-diyuk-idx="${partnerIdx}"]`),
    ).toHaveClass(/is-tethered/);
    await diyukBtn.click();
    await expect(diyukBtn).toHaveAttribute("aria-expanded", "false");
    await expect(diffPanel).toBeHidden();

    // Pin to Study Desk (SlidingPaneStack) & collapse/expand spine, then toggle off
    const deskBtn = slip.getByRole("button", { name: "שולחן לימוד" });
    await expect(deskBtn).toHaveAttribute("aria-pressed", "false");
    await deskBtn.click();
    await expect(deskBtn).toHaveAttribute("aria-pressed", "true");
    const desk = page.getByRole("complementary", { name: /שולחן הלימוד/ });
    await expect(desk).toBeVisible();
    await desk.getByRole("button", { name: "כווץ טור לשדרה" }).click();
    await expect(desk.locator(".sliding-pane.is-collapsed")).toHaveCount(1);
    await desk.getByRole("button", { name: /הרחב טור לימוד/ }).click();
    await expect(desk.locator(".sliding-pane.is-collapsed")).toHaveCount(0);
    // Collapse-to-spine icon matches left-anchored Study Desk in both HE and EN modes
    await page.keyboard.press("l");
    const collapseSvg = page.locator("#sliding-pane-stack .sliding-pane-btns svg").first();
    await expect(collapseSvg).toHaveCSS("transform", "none");
    await page.keyboard.press("l");
    await deskBtn.click();
    await expect(deskBtn).toHaveAttribute("aria-pressed", "false");
    await expect(desk).toBeHidden();

    // Pin inline popin beneath segment, then toggle off
    const popinBtn = slip.getByRole("button", { name: "הצמד מתחת לפסקה" });
    await expect(popinBtn).toHaveAttribute("aria-pressed", "false");
    await popinBtn.click();
    await expect(popinBtn).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".inline-popin-card")).toHaveCount(1);
    await popinBtn.click();
    await expect(popinBtn).toHaveAttribute("aria-pressed", "false");
    await expect(page.locator(".inline-popin-card")).toHaveCount(0);
  });

  test("Interactive Argument Blueprint, ToC time/difficulty pills, and Click-Any-Word Lookup (offline concordance + live Sefaria Words API)", async ({
    page,
  }) => {
    // Mock live Sefaria Words API for deterministic XSS-sanitized lexicon check
    await page.route("https://www.sefaria.org/api/words/**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            headword: "חֹשֶׁךְ",
            parent_lexicon: "Jastrow Dictionary",
            content: {
              senses: [
                {
                  definition: "<b>darkness</b>, obscurity <script>window.__xss=1</script>",
                },
              ],
            },
          },
        ]),
      });
    });

    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    // ToC time/difficulty pill (expand first section & year since ToC defaults to collapsed)
    const toc = page.getByRole("complementary", { name: "תוכן העניינים" });
    await toc.locator(".toc-section-header").first().click();
    await toc.locator(".toc-section-block").first().locator(".toc-year-toggle").first().click();
    await expect(toc.locator(".toc-time-pill").first()).toBeVisible();

    // MiniOutline heat-bars & Argument Blueprint
    const miniOutline = page.getByRole("navigation", { name: "ניווט במאמר" });
    await expect(miniOutline.locator(".mini-pill-heat").first()).toBeVisible();
    await miniOutline.getByRole("button", { name: "מפת המהלך" }).click();

    const blueprint = page.getByRole("region", {
      name: "תרשים מהלך הסוגיה במאמר",
    });
    await expect(blueprint).toBeVisible();
    await blueprint.locator(".blueprint-tether-pill").first().click();
    await expect(page).toHaveURL(/kushya=/);

    // Click-Any-Word Lookup via Word Lookup mode toggle
    await page.getByRole("button", { name: "מילון מילים" }).click();
    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    await seg2.locator(".makor-passage").first().click({ position: { x: 40, y: 14 } });

    const wordDialog = page.locator("#word-lookup-popover");
    await expect(wordDialog).toBeVisible();
    await expect(wordDialog.getByRole("tab", { name: /בשם משמואל/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    // Switch to Sefaria Lexicon tab -> verifies sanitized plain-text definition & zero script injection
    await wordDialog.getByRole("tab", { name: /מילון ספריא/ }).click();
    await expect(wordDialog.getByText("Jastrow Dictionary")).toBeVisible();
    await expect(wordDialog.getByText(/darkness, obscurity/)).toBeVisible();
    expect(await page.evaluate(() => Boolean(window.__xss))).toBe(false);

    await page.keyboard.press("Escape");
    await expect(wordDialog).toBeHidden();
  });

  test("4-Quadrant Compass Ego-Graph, zero-flood /topics/questions, /topics/graph Explorer + Trail Bar, Print QR, #layer share, and :dir(rtl) isolation", async ({
    page,
  }) => {
    const requestedMaamarShards: string[] = [];
    page.on("request", (req) => {
      if (req.url().includes("/data/maamarim/")) {
        requestedMaamarShards.push(req.url());
      }
    });

    // 1. Cold load /topics/questions -> ZERO eager all-maamar shard flood!
    await page.goto("/topics/questions");
    await expect(
      page.getByRole("heading", { name: /מטריצת קושיות חוזרות לאורך השנים/ }),
    ).toBeVisible();
    expect(requestedMaamarShards).toHaveLength(0);

    // 2. Explore & Graph pillar -> Graph Explorer child sub-tab: Scite Intent, Tier 1-7 Genealogy, and IDF Shortest-Path Bridge
    await page.getByRole("link", { name: "התפתחות וגרף" }).click();
    await expect(page).toHaveURL(/\/topics\/river$/);
    await page.getByRole("link", { name: "סייר הגרף והשרשראות" }).click();
    await expect(page).toHaveURL(/\/topics\/graph$/);
    await expect(page.getByRole("tab", { name: "ניתוח כוונת ציטוט (Scite)" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    await page.getByRole("tab", { name: "עץ שלשלת המקורות (שכבות 1–7)" }).click();
    const genRegion = page.getByRole("region", { name: "עץ שלשלת המקורות (שכבות 1–7)" });
    await expect(genRegion).toBeVisible();
    await expect(genRegion.getByRole("tree").first()).toBeVisible();
    // Author & work/source popups inside Citation Genealogy Tree
    const genAuthorBtn = genRegion
      .locator("button.master-name-link, button.author-profile-link")
      .first();
    await expect(genAuthorBtn).toBeVisible();
    await genAuthorBtn.click();
    await expect(page.locator("#dynasty-master-popup, #author-work-popup").first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator("#dynasty-master-popup, #author-work-popup")).toHaveCount(0);

    await page.getByRole("tab", { name: "גשר קצר ביותר בין מאמרים (k=3)" }).click();
    // Zero underscores in Shortest-Path Bridge hop labels / edge labels
    const bridgeBox = page.locator(".bridge-hops-flow").first();
    await expect(bridgeBox).toBeVisible();
    expect(await bridgeBox.innerText()).not.toContain("_");
    // Clicking a non-maamar bridge hop across the rendered k=3 routes opens a real popup
    const bridgeHopBtn = page.locator(".bridge-hops-flow button").first();
    await expect(bridgeHopBtn).toBeVisible();
    await bridgeHopBtn.click();
    await expect(
      page.locator("#entity-snippet-popup, #dynasty-master-popup, #author-work-popup").first(),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(
      page.locator("#entity-snippet-popup, #dynasty-master-popup, #author-work-popup"),
    ).toHaveCount(0);

    const launchBtn = page.getByRole("button", {
      name: "הפעל מסלול מודרך בקורא",
    });
    await expect(launchBtn.first()).toBeVisible();
    await launchBtn.first().click();
    await expect(page.locator("#graph-trail-bar")).toBeVisible();
    await page
      .locator("#graph-trail-bar")
      .getByRole("button", { name: "סיום מסלול" })
      .click();
    await expect(page.locator("#graph-trail-bar")).toHaveCount(0);

    // 3. In-reader 4-Quadrant Compass Ego-Graph + :dir(rtl) vs English dir="ltr" directional SVG isolation
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    await page.getByRole("button", { name: "מצפן קשרים" }).click();
    const compass = page.locator("#compass-ego-graph");
    await expect(compass).toBeVisible();
    await expect(compass.getByRole("tree")).toBeVisible();

    // Every node in the compass must be clickable (no inert div[role="treeitem"])
    await expect(compass.locator('div[role="treeitem"]')).toHaveCount(0);
    const allTreeItems = compass.locator('[role="treeitem"]');
    const itemCount = await allTreeItems.count();
    expect(itemCount).toBeGreaterThan(0);

    // Full-grid SVG Bezier connection lines should be rendered on desktop
    const edgePaths = compass.locator(".compass-edges-svg .compass-edge-path");
    await expect(edgePaths.first()).toBeVisible();
    await expect(edgePaths).toHaveCount(itemCount);

    // Clicking a top citation node opens a citation-like popup with fragment and working Sefaria link (no %3A / External:)
    const topBtn = compass.locator(".compass-quad-top button[role='treeitem']").first();
    await expect(topBtn).toBeVisible();
    await topBtn.click();
    const popup = page.locator("#compass-node-popup");
    await expect(popup).toBeVisible();
    const sefariaLink = popup.locator('a[href^="https://www.sefaria.org/"]').first();
    await expect(sefariaLink).toBeVisible();
    const sefHref = await sefariaLink.getAttribute("href");
    expect(sefHref).not.toContain("%3A");
    expect(sefHref).not.toContain("External");
    // Escape closes the popup while keeping the compass open
    await page.keyboard.press("Escape");
    await expect(popup).toHaveCount(0);
    await expect(compass).toBeVisible();

    // Clicking a left/right Maamar node opens a popup with loaded fragment; centering keeps compass in view & animates
    const initialCenterId = await compass.getAttribute("data-center-maamar-id");
    const maamarChip = compass
      .locator(
        '.compass-quad-left button[role="treeitem"], .compass-quad-right button[role="treeitem"]',
      )
      .filter({ hasText: /תע?ר/ })
      .first();
    await expect(maamarChip).toBeVisible();
    await maamarChip.click();
    await expect(popup).toBeVisible();
    await expect(popup.locator(".compass-popup-excerpt")).toBeVisible();
    const centerBtn = popup.getByRole("button", { name: /מרכז במצפן/ });
    await expect(centerBtn).toBeVisible();
    await centerBtn.click();
    await expect(compass).toBeVisible();
    await expect(compass).not.toHaveAttribute("data-center-maamar-id", initialCenterId ?? "");
    await expect(compass).toBeInViewport();
    const seqVal = Number(await compass.getAttribute("data-transition-seq"));
    expect(seqVal).toBeGreaterThanOrEqual(1);
    const backBtn = compass.getByRole("button", { name: /חזרה למאמר הקודם/ });
    await expect(backBtn).toBeVisible();
    await backBtn.click();
    await expect(compass).toHaveAttribute("data-center-maamar-id", initialCenterId ?? "");

    // Bottom Shared Concepts/Meshalim/Halacha Bridges link opens dedicated /topics/node page
    const bottomLink = compass.locator('.compass-quad-bottom a[role="treeitem"]').first();
    await expect(bottomLink).toBeVisible();
    const bottomHref = await bottomLink.getAttribute("href");
    expect(bottomHref).toContain("/topics/node?id=");
    await bottomLink.click();
    await expect(page.locator("#graph-node-page-title")).toBeVisible();
    await expect(page.locator(".graph-node-page .graph-node-link-card").first()).toBeVisible();

    // Constellation graph renders non-hairball radial spokes + nodes on /topics/node
    // with bidirectional hover highlighting between graph nodes and related concept cards
    const constellation = page.locator("[data-constellation-graph='1']");
    await expect(constellation).toBeVisible();
    const firstGraphNode = constellation.locator(".constellation-node").first();
    await expect(firstGraphNode).toBeVisible();
    await expect(firstGraphNode).toHaveAttribute("data-node-id", /.+/);
    const hoveredId = assertDefined(
      await firstGraphNode.getAttribute("data-node-id"),
      "hoveredId",
    );
    const matchingCard = page.locator(
      `.constellation-cards .graph-node-related-chip[data-node-id="${hoveredId}"]`,
    );
    await expect(matchingCard).toBeVisible();

    await firstGraphNode.hover();
    await expect(firstGraphNode).toHaveClass(/\bis-active\b/);
    await expect(matchingCard).toHaveClass(/\bis-active\b/);

    await matchingCard.hover();
    await expect(matchingCard).toHaveClass(/\bis-active\b/);
    await expect(firstGraphNode).toHaveClass(/\bis-active\b/);

    await firstGraphNode.focus();
    await expect(matchingCard).toHaveClass(/\bis-active\b/);

    // Clicking a Classical Source ref chip on /topics/node opens the shared snippet popup
    const nodeSourceChip = page
      .locator(
        '.graph-node-chip-grid.is-sources button[data-sefaria-ref]:not([data-sefaria-ref^="External:"])',
      )
      .first();
    await expect(nodeSourceChip).toBeVisible();
    await nodeSourceChip.click();
    const nodeSrcPopup = page.locator("#entity-snippet-popup");
    await expect(nodeSrcPopup).toBeVisible();
    await expect(nodeSrcPopup.locator(".compass-popup-excerpt")).toBeVisible({ timeout: 15_000 });
    await page.keyboard.press("Escape");
    await expect(nodeSrcPopup).toHaveCount(0);

    // /topics/expounders displays inline base source snippets and links angles to /topics/node
    await page.goto("/topics/expounders");
    await expect(page.locator(".expounder-base-snippet").first()).toBeVisible({ timeout: 20_000 });
    const firstExtExpounder = page.locator("button.provider-pill.is-interactive").first();
    await expect(firstExtExpounder).toBeVisible();
    await firstExtExpounder.click();
    await expect(nodeSrcPopup).toBeVisible();
    await expect(
      nodeSrcPopup
        .locator(".compass-popup-excerpt, .compass-popup-note, .compass-popup-empty")
        .first(),
    ).toBeVisible({ timeout: 15_000 });
    await page.keyboard.press("Escape");
    await expect(nodeSrcPopup).toHaveCount(0);

    const firstAngleLink = page.locator("a.expounder-angle-link").first();
    await expect(firstAngleLink).toBeVisible();
    expect(await firstAngleLink.getAttribute("href")).toContain("/topics/node?id=angle");
    await firstAngleLink.click();
    await expect(page.locator("#graph-node-page-title")).toBeVisible();
    await expect(page.locator(".graph-node-source-snippet")).toBeVisible({ timeout: 15_000 });

    // Navigate back to reader for the remaining assertions
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    // Verify :dir(rtl) mirrors directional icon in Hebrew, and dir="ltr" does NOT mirror it in English
    await page
      .getByRole("navigation", { name: "ניווט במאמר" })
      .getByRole("button", { name: "מפת המהלך" })
      .click();
    const dirIcon = page.locator(".blueprint-connector.icon-directional").first();
    await expect(dirIcon).toBeVisible();
    const heTransform = await dirIcon.evaluate((el) => getComputedStyle(el).transform);
    expect(heTransform).toContain("-1");

    await page.keyboard.press("l");
    const enTransform = await dirIcon.evaluate((el) => getComputedStyle(el).transform);
    expect(enTransform).toBe("none");
    await page.keyboard.press("l");

    // 4. Print presets + corner SVG QR code & #layer= Chavrusa standoff share round-trip
    await expect(page.locator(".print-only-qr svg path")).toHaveCount(1);
    await page.getByRole("button", { name: /הדפס דף לימוד/ }).click();
    const printDialog = page.getByRole("dialog", {
      name: "אפשרויות הדפסת דף לימוד",
    });
    await expect(printDialog.getByRole("button", { name: /5 דק׳/ })).toBeVisible();
    await printDialog.getByRole("button", { name: /1 דק׳/ }).click();
    await expect(printDialog.locator("#popt-hearot")).not.toBeChecked();
    await page.keyboard.press("Escape");

    // Save a personal note and click Chavrusa Share -> generates #layer= hash and banner
    const seg2 = page.getByRole("region", { name: "אות ב׳" });
    await seg2.getByRole("button", { name: "הערה", exact: true }).click();
    await seg2.getByPlaceholder(/כתוב כאן חידוש/).fill("חידוש חברותא לבדיקה");
    await seg2.getByRole("button", { name: "שמור" }).click();

    await page.getByRole("button", { name: "שיתוף חברותא" }).click();
    await expect
      .poll(() => page.evaluate(() => window.location.hash))
      .toMatch(/^#layer=/);
    await expect(page.locator(".shared-layer-banner")).toBeVisible();

    // Importing a shared layer must MERGE with (never overwrite) the learner's own note
    const sharedUrl = await page.evaluate(() => window.location.href);
    await page.evaluate(() => {
      const raw = localStorage.getItem("sm_notes_v1") ?? "{}";
      const notes = JSON.parse(raw) as Record<string, { text: string }>;
      for (const entry of Object.values(notes)) {
        entry.text = "הערה פרטית שלי";
      }
      localStorage.setItem("sm_notes_v1", JSON.stringify(notes));
    });
    await page.goto("about:blank");
    await page.goto(sharedUrl);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    const banner = page.locator(".shared-layer-banner");
    await expect(banner).toBeVisible();
    await banner.getByRole("button", { name: "שמור להערות שלי" }).click();
    await expect(banner).toHaveCount(0);
    const mergedText = await page.evaluate(() => {
      const notes = JSON.parse(localStorage.getItem("sm_notes_v1") ?? "{}") as Record<
        string,
        { text: string }
      >;
      return Object.values(notes)
        .map((n) => n.text)
        .join("|");
    });
    expect(mergedText).toContain("הערה פרטית שלי");
    expect(mergedText).toContain("חידוש חברותא לבדיקה");
  });

  test("Focus mode fills full width, Study Desk keeps main column wide at 1920px, and re-clicking open citation pulses popup", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    // 1. Focus mode collapses ToC and expands #view-reader across the viewport (not trapped in 350px column)
    await page.locator("#btn-focus-mode").click();
    await expect(page.locator("html")).toHaveAttribute("data-focus-mode", "true");
    const readerBox = assertDefined(await page.locator("#view-reader").boundingBox(), "readerBox");
    expect(readerBox.width).toBeGreaterThan(1500);
    await page.locator("#btn-focus-mode").click();
    await expect(page.locator("html")).not.toHaveAttribute("data-focus-mode");

    // 2. Open citation 6, pin to Study Desk at 1920px, and verify #sefer-sheet stays wide (>= 850px)
    const citId = assertDefined(firstMaamar.citations?.[5]?.citation_id, "citations[5].citation_id");
    const anchor = page
      .locator(`.cit-phrase[data-cit-id="${citId}"], .cit-sup[data-cit-id="${citId}"]`)
      .first();
    await anchor.click();
    const slip = page.locator("#citation-slip").getByRole("dialog").first();
    await expect(slip).toBeVisible();
    const deskBtn = slip.getByRole("button", { name: "שולחן לימוד" });
    await deskBtn.click();
    await expect(page.getByRole("complementary", { name: /שולחן הלימוד/ })).toBeVisible();
    const sheetBox = assertDefined(await page.locator("#sefer-sheet").boundingBox(), "sheetBox");
    expect(sheetBox.width).toBeGreaterThan(850);
    await deskBtn.click();
    await expect(page.getByRole("complementary", { name: /שולחן הלימוד/ })).toBeHidden();

    // 3. Re-clicking the already-open citation pulses the popup via WAAPI
    await anchor.click();
    await expect
      .poll(() =>
        page.evaluate(() => {
          const card = document.querySelector('#citation-slip aside[data-slip-role="active"]');
          return card
            ? card.getAnimations().length > 0 || card.getAttribute("data-slip-pulse") === "true"
            : false;
        }),
      )
      .toBe(true);
  });
});
