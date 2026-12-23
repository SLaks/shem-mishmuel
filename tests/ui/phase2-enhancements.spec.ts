import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";
import { FIRST_MAAMAR_ID, RICH_MAAMAR_ID, flatToc, loadMaamar } from "./corpus.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);
const richMaamar = loadMaamar(RICH_MAAMAR_ID);
const vayigashMashal = loadMaamar("vayigash-5672-01");
const liturgyMaamar = loadMaamar("vayeshev-5671-02");
const contrastMaamar = loadMaamar("chanukah-5671-06");

interface ExpounderFixture {
  readonly maamarId: string;
  readonly footnote: number;
  readonly headerHe: string;
}

function findExpounderFixture(): ExpounderFixture {
  for (const entry of flatToc) {
    const doc = loadMaamar(entry.maamar_id);
    const idx = (doc.citations ?? []).findIndex(
      (c) => (c.expounding_sources ?? []).some((e) => Boolean(e.stance)),
    );
    if (idx !== -1) {
      return { maamarId: entry.maamar_id, footnote: idx + 1, headerHe: doc.title.header_he };
    }
  }
  throw new Error("No citation with stance-tagged expounding_sources found in corpus");
}

const expounderFixture = findExpounderFixture();

test.describe("Phase 2 Enhancements: Cross-Year Matrix, Liturgy, Expounders 2.0, Girsa Badges & Correspondences", () => {
  test("1. Cross-Year River & Comparative Matrix lazy load, mode switcher, mobile year-pill switcher, and SeferReader header badge", async ({
    page,
  }) => {
    const requestedMaamarShards: string[] = [];
    page.on("request", (req) => {
      if (req.url().includes("/data/maamarim/")) {
        requestedMaamarShards.push(req.url());
      }
    });

    // Cold load /topics/river -> loads cross_year_matrix.json lazily with ZERO eager maamar shard flood
    await page.goto("/topics/river");
    const riverView = page.locator('[data-cross-year-view="1"]');
    await expect(riverView).toBeVisible();
    await expect(riverView.locator('[data-river-panel="1"]')).toBeVisible();
    await expect(riverView.locator(".river-era-band")).toHaveCount(3);
    await expect(riverView.locator(".river-stop-card").first()).toBeVisible();
    expect(requestedMaamarShards).toHaveLength(0);

    // River is always visible vertically next to the cards, has directional arrowheads,
    // does NOT scroll on hover, and supports hover/click highlight + guided trail
    await expect(riverView.locator(".river-curve[marker-end]").first()).toBeVisible();
    await expect(riverView.locator("h3")).toHaveCount(0);
    await expect(riverView.locator(".river-axis-tick", { hasText: "עת״ר" })).toBeVisible();
    await expect(riverView.locator(".river-axis-tick", { hasText: "עטר״ת" })).toBeVisible();
    const svgBox = assertDefined(
      await riverView.locator(".river-timeline-svg").boundingBox(),
      "svgBox",
    );
    const railBox = assertDefined(
      await riverView.locator(".river-cards-rail").boundingBox(),
      "railBox",
    );
    expect(svgBox.height).toBeGreaterThan(svgBox.width);
    expect(Math.abs(svgBox.y - railBox.y)).toBeLessThan(40);
    // Verify all SVG text labels stay strictly inside the SVG bounding box (no RTL text-anchor clipping)
    const clippedLabels = await riverView.locator(".river-timeline-svg").evaluate((svg) => {
      const sBox = svg.getBoundingClientRect();
      const bad: (string | null)[] = [];
      svg.querySelectorAll("text").forEach((t) => {
        const b = t.getBoundingClientRect();
        if (
          b.left < sBox.left - 1 ||
          b.right > sBox.right + 1 ||
          b.top < sBox.top - 1 ||
          b.bottom > sBox.bottom + 1
        ) {
          bad.push(t.textContent);
        }
      });
      return bad;
    });
    expect(clippedLabels).toEqual([]);
    const firstNode = riverView.locator("[data-river-node]").first();
    const firstNodeId = assertDefined(
      await firstNode.getAttribute("data-river-node"),
      "firstNodeId",
    );
    await firstNode.scrollIntoViewIfNeeded();
    const scrollBeforeHover = await page.evaluate(() => window.scrollY);
    await firstNode.hover();
    await expect(
      riverView.locator(`.river-stop-card[data-river-maamar="${firstNodeId}"]`),
    ).toHaveClass(/is-river-highlighted/);
    const scrollAfterHover = await page.evaluate(() => window.scrollY);
    expect(scrollAfterHover).toBe(scrollBeforeHover);

    // Show full details toggle reveals the Comparative Matrix BELOW the always-visible River
    await riverView.locator('[data-toggle-full-details="1"]').click();
    await expect(riverView.locator('[data-river-panel="1"]')).toBeVisible();
    const matrixPanel = riverView.locator('[data-matrix-panel="1"]');
    await expect(matrixPanel).toBeVisible();
    const cols = matrixPanel.locator(".matrix-desktop-scroll [data-matrix-col]");
    expect(await cols.count()).toBeGreaterThanOrEqual(2);
    await expect(
      matrixPanel.locator(".matrix-desktop-scroll").getByText("מקור הפתיחה").first(),
    ).toBeVisible();
    await expect(
      matrixPanel.locator(".matrix-desktop-scroll").getByText("היסוד המרכזי").first(),
    ).toBeVisible();

    // Mobile (< 768px) degrades cleanly to year-pill switcher
    await page.setViewportSize({ width: 390, height: 844 });
    const mobileSwitcher = matrixPanel.locator('[data-matrix-mobile="1"]');
    await expect(mobileSwitcher).toBeVisible();
    const yearTabs = mobileSwitcher.getByRole("tab");
    expect(await yearTabs.count()).toBeGreaterThanOrEqual(2);
    await yearTabs.nth(1).click();
    await expect(yearTabs.nth(1)).toHaveAttribute("aria-selected", "true");
    await expect(mobileSwitcher.getByRole("tabpanel")).toBeVisible();
    await page.setViewportSize({ width: 1280, height: 900 });

    // Opening a source from the Cross-Year River launches the guided trail bar
    await riverView.locator(".river-stop-card").first().click();
    const trailBar = page.locator("#graph-trail-bar");
    await expect(trailBar).toBeVisible();
    // Graph Trail slides away with the main header when scrolling down and returns on scroll up
    await page.evaluate(() => {
      window.scrollTo(0, 500);
    });
    await expect(page.locator("header.top-bar")).toHaveAttribute("data-scroll-hidden", "true");
    await expect
      .poll(() => trailBar.evaluate((el) => el.getBoundingClientRect().bottom))
      .toBeLessThanOrEqual(2);
    await page.evaluate(() => {
      window.scrollTo(0, 350);
    });
    await expect(page.locator("header.top-bar")).not.toHaveAttribute("data-scroll-hidden", "true");
    await expect
      .poll(() => trailBar.evaluate((el) => el.getBoundingClientRect().top))
      .toBeGreaterThanOrEqual(40);
    await page.evaluate(() => {
      window.scrollTo(0, 0);
    });
    await trailBar.getByRole("button", { name: "סיום מסלול" }).click();

    // GraphExplorerPanel does NOT duplicate the "נהר השנים" tab or the collapsible heading
    await page.goto("/topics/graph");
    await expect(
      page.locator('.graph-explorer-panel [role="tab"]', { hasText: "נהר השנים" }),
    ).toHaveCount(0);
    await expect(page.locator(".graph-explorer-panel > h3.graph-section-heading")).toHaveCount(0);

    // SeferReader surfaces subtle header badge "עוד שנים על מקור זה (N)" jumping to focused cross-year group
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    const crossYearBadge = page.locator('[data-cross-year-badge="1"]');
    await expect(crossYearBadge).toBeVisible();
    await expect(crossYearBadge).toContainText(/עוד שנים על מקור זה \(\d+\)/);
    await expect(crossYearBadge).toHaveAttribute("data-cross-year-group-id", /.+/);
    await crossYearBadge.click();
    await expect(page).toHaveURL(/\/topics\/river/);
    await expect(page.locator("[data-active-group]").first()).toBeVisible();
  });

  test("2. buildGenealogyRoots accurate chronology tier (no hardcoded T3 on Sfas Emes) and Scite intent filters", async ({
    page,
  }) => {
    await page.goto("/topics/graph");

    // Scite intent filter pills render and filter cleanly
    const intentBar = page.locator('[data-scite-intent-filters="1"]');
    await expect(intentBar).toBeVisible();
    const filterBtns = intentBar.getByRole("button");
    expect(await filterBtns.count()).toBeGreaterThanOrEqual(2);
    await filterBtns.nth(1).click();
    await expect(filterBtns.nth(1)).toHaveAttribute("aria-pressed", "true");
    await filterBtns.first().click();

    // Genealogy Tree verifies accurate chronology tier tags on Chassidic ancestor roots (T6, never hardcoded T3)
    // and confirms post-Avnei-Nezer peers (Sfas Emes) are never misclassified as pre-Avnei-Nezer triad roots.
    await page.getByRole("tab", { name: "עץ שלשלת המקורות (שכבות 1–7)" }).click();
    const treeRegion = page.getByRole("region", { name: "עץ שלשלת המקורות (שכבות 1–7)" });
    await expect(treeRegion).toBeVisible();
    await expect(treeRegion.getByRole("tree").first()).toBeVisible();

    const chassidicRootNode = treeRegion
      .locator(".genealogy-node-box")
      .filter({ hasText: /חידושי הרי["״]ם|קדושת לוי|תפארת שלמה/ })
      .first();
    await expect(chassidicRootNode).toBeVisible();
    await expect(chassidicRootNode.locator(".genealogy-tier-tag")).toContainText("T6");
    await expect(chassidicRootNode.locator(".genealogy-tier-tag")).not.toContainText("T3");
    await expect(
      treeRegion.locator(".genealogy-node-box").filter({ hasText: "שפת אמת" }),
    ).toHaveCount(0);
  });

  test("3. Expounders 2.0 stance chips, supercommentary tags, and 2-column Disputation view (CitationSlip & Iyun)", async ({
    page,
  }) => {
    // Part A: CitationSlip Expounders tab on a live citation with stance-tagged expounders
    await page.goto(
      `/maamar/${expounderFixture.maamarId}?footnote=${String(expounderFixture.footnote)}`,
    );
    await waitForReaderReady(page, expounderFixture.headerHe);

    const slip = page.locator("#citation-slip").getByRole("dialog").first();
    await expect(slip).toBeVisible();
    const expTab = slip.getByRole("tab", { name: /מפרשים/ });
    await expect(expTab).toBeVisible();
    await expTab.click();

    // Verify stance chip renders on expounders
    await expect(slip.locator("[data-stance-chip]").first()).toBeVisible();

    // Toggle 2-column Disputation view inside CitationSlip Expounders tab
    const dispBtn = slip.locator('[data-toggle-expounder-disputation="1"]');
    await expect(dispBtn).toBeVisible();
    await dispBtn.click();
    const slipDisp = slip.locator('[data-disputation-view="1"]').first();
    await expect(slipDisp).toBeVisible();
    await expect(slipDisp.locator('[data-disputation-col="sm"]')).toBeVisible();
    await expect(slipDisp.locator('[data-disputation-col="contrast"]')).toBeVisible();
    await expect(slipDisp).toContainText("שיטת שם משמואל");
    await expect(slipDisp.locator('[data-disputation-col="contrast"]')).toContainText(
      /מרחיב|מסכים|קריאה מקבילה|שיטה חולקת/,
    );

    // Part B: Iyun dialectical_contrast card on chanukah-5671-06 (Tier-1 iyun parallel)
    await page.goto("/maamar/chanukah-5671-06");
    await waitForReaderReady(page, contrastMaamar.title.header_he);

    const contrastCard = page
      .locator('.iyun-card[data-rel-type="dialectical_contrast"]')
      .first();
    await expect(contrastCard).toBeVisible();
    await expect(contrastCard.locator(".stance-chip.is-disagrees")).toContainText("חולק");
    const iyunDispBtn = contrastCard.locator("[data-toggle-disputation]");
    await expect(iyunDispBtn).toBeVisible();
    await iyunDispBtn.click();
    const iyunDisp = contrastCard.locator('[data-disputation-view="1"]');
    await expect(iyunDisp).toBeVisible();
    await expect(iyunDisp).toContainText("שיטה חולקת");
    await expect(iyunDisp.locator('[data-disputation-col="sm"] blockquote')).not.toBeEmpty();
    await expect(iyunDisp.locator('[data-disputation-col="contrast"] blockquote')).not.toBeEmpty();
  });

  test("4. Typed girsa_variant_kind badge with verified vs. client-heuristic provenance in DiyukWordDiff", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?footnote=6`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const slip = page.locator("#citation-slip").getByRole("dialog").first();
    await expect(slip).toBeVisible();
    const diyukBtn = slip.getByRole("button", { name: /השוואת לשון/ });
    await diyukBtn.click();

    const diffPanel = slip.locator('[data-diyuk-diff="1"]');
    await expect(diffPanel).toBeVisible();
    const girsaBadge = diffPanel.locator("[data-girsa-kind]");
    await expect(girsaBadge).toBeVisible();
    await expect(girsaBadge).toHaveAttribute(
      "data-girsa-kind",
      /^(intentional_reframe|alternative_girsa|memory_paraphrase|exact_match)$/,
    );
    await expect(girsaBadge).toHaveAttribute(
      "data-girsa-provenance",
      /^(blind_verified|deterministic_heuristic)$/,
    );
    await expect(girsaBadge.locator(".girsa-prov-tag")).toBeVisible();
  });

  test("5. Distill-style CorrespondenceCard (Halacha <-> Chassidus & Mashal <-> Nimshal) with SVG curves and Makor pulse", async ({
    page,
  }) => {
    // Halacha <-> Chassidus correspondence card on vayeshev-5680-01
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const corrCard = page.locator('[data-correspondence-card="1"]');
    await expect(corrCard).toBeVisible();
    await expect(corrCard).toHaveAttribute("data-correspondence-kind", "halacha_chassidus");
    await expect(corrCard.locator(".correspondence-curves-svg path").first()).toBeVisible();

    const firstSrcClause = corrCard.locator('[data-corr-side="source"][data-corr-pair="0"]');
    const firstTgtClause = corrCard.locator('[data-corr-side="target"][data-corr-pair="0"]');
    await firstSrcClause.hover();
    await expect(firstTgtClause).toHaveClass(/is-linked/);

    const targetSeg = assertDefined(
      await firstSrcClause.getAttribute("data-corr-seg"),
      "targetSeg",
    );
    await firstSrcClause.click();
    await expect(page.locator(`#seg-${targetSeg}`)).toHaveClass(/correspondence-seg-pulse/);

    // Mashal <-> Nimshal correspondence card on vayigash-5672-01
    await page.goto("/maamar/vayigash-5672-01");
    await waitForReaderReady(page, vayigashMashal.title.header_he);
    const mashalCorr = page.locator('[data-correspondence-card="1"]');
    await expect(mashalCorr).toBeVisible();
    await expect(mashalCorr).toContainText(/משל/);
  });

  test("6. Liturgy category support (HE + EN) and Implicit-Allusion Tier-2 lens gating", async ({
    page,
  }) => {
    // Check SourcesView liturgy pill & card (Hebrew + English)
    await page.goto("/sources");
    const liturgyPill = page.locator('#source-corpus-pills a[data-corp="liturgy"]');
    await expect(liturgyPill).toBeVisible();
    await expect(liturgyPill).toContainText("סידור ופיוט");
    await liturgyPill.click();
    await expect(page).toHaveURL(/\/sources\/liturgy/);
    await expect(page.locator("#sources-content .index-card").first()).toBeVisible();

    // Switch to English UI -> shows Liturgy & Piyyut
    await page.keyboard.press("l");
    await expect(liturgyPill).toContainText(/Liturgy/i);
    await page.keyboard.press("l");

    // Check CitationSlip & Hearot liturgy badge on vayeshev-5671-02 (contains liturgy ref)
    await page.goto("/maamar/vayeshev-5671-02");
    await waitForReaderReady(page, liturgyMaamar.title.header_he);
    await expect(page.locator(".hearot-section .category-badge-liturgy").first()).toBeVisible();

    // Check Implicit-Allusion Tier-2 polish on vayeshev-5671-01 (visible at lens >= 3, quiet at lens 2)
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(
      page.locator('.hearot-section [data-implicit-allusion-badge="1"]').first(),
    ).toBeVisible();
    const implicitSup = page.locator('.cit-sup[data-cit-mode="implicit_allusion"]').first();
    await expect(implicitSup).toBeVisible();
    await page.getByRole("link", { name: /מקור וציון/ }).click();
    await expect(page).toHaveURL(/lens=2/);
    await expect(implicitSup).toBeHidden();
  });

  test("7. UI Polish: Collapsible /topics sections, clickable tag filters, EN arrow direction, parsha casing, and non-clickable cursor scoping", async ({
    page,
  }) => {
    // 5-pillar layout + Tier-2 sub-tabs + Collapse All on multi-section /topics/questions
    await page.goto("/topics/questions");
    await expect(page.locator(".index-subtabs a.subtab-btn")).toHaveCount(5);
    await expect(page.locator(".topics-child-tabs a.topics-child-tab")).toHaveCount(2);
    await expect(page.locator('[data-topics-section-toggle="kushya-matrix"]')).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    await expect(page.locator('[data-topics-section-toggle="kushya-single"]')).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    const collapseAllBtn = page.locator('[data-topics-collapse-all="1"]');
    await expect(collapseAllBtn).toBeVisible();
    await collapseAllBtn.click();
    await expect(collapseAllBtn).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator('[data-topics-section-toggle="kushya-matrix"]')).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await expect(page.locator('[data-topics-section-toggle="kushya-single"]')).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await collapseAllBtn.click();
    await expect(page.locator('[data-topics-section-toggle="kushya-matrix"]')).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    await expect(page.locator('[data-topics-section-toggle="kushya-single"]')).toHaveAttribute(
      "aria-expanded",
      "true",
    );

    // Clickable tags + category filter bar + collapsible sections in /topics/meshalim
    await page.goto("/topics/meshalim");
    await expect(page.locator('[data-topics-filter-bar="meshalim"]')).toBeVisible();
    await expect(page.locator('[data-topics-collapse-all="1"]')).toBeVisible();
    const firstTag = page.locator("[data-mashal-tag-filter]").first();
    await expect(firstTag).toBeVisible();
    await firstTag.click();
    await expect(firstTag).toHaveAttribute("aria-pressed", "true");
    await expect(page).toHaveURL(/[?&]q=/);
    await firstTag.click();
    await expect(firstTag).toHaveAttribute("aria-pressed", "false");

    // /topics concepts filter bar, zero duplicate header/tag, single-category hidden header, & URL-synced Group by
    await page.goto("/topics");
    const conceptsBar = page.locator('[data-topics-filter-bar="concepts"]');
    await expect(conceptsBar).toBeVisible();
    const allSectionCount = await page
      .locator("#topics-content [data-topics-section^='facet-']")
      .count();
    expect(allSectionCount).toBeGreaterThan(1);
    const secondFacetPill = conceptsBar.locator("[data-topics-filter-pill]").nth(1);
    const secondFacetId = assertDefined(
      await secondFacetPill.getAttribute("data-topics-filter-pill"),
      "secondFacetId",
    );
    await secondFacetPill.click();
    await expect(secondFacetPill).toHaveAttribute("aria-pressed", "true");
    await expect(page).toHaveURL(/[?&]cat=/);
    await expect(page.locator("#topics-content [data-topics-section^='facet-']")).toHaveCount(1);
    // Single matching category hides the redundant collapsible header toggle
    await expect(page.locator("#topics-content [data-topics-section-toggle]")).toHaveCount(0);
    // Card tags never duplicate the enclosing facet header
    await expect(secondFacetPill).toHaveAttribute("data-topics-filter-pill", /.+/);
    await expect(
      page.locator(`#topics-content [data-topic-facet-filter="${secondFacetId}"]`),
    ).toHaveCount(0);
    await expect(page.locator('[data-topics-clear-filters="1"]')).toBeVisible();
    await page.locator('[data-topics-clear-filters="1"]').click();
    await expect(conceptsBar.locator('[data-topics-filter-pill="all"]')).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(page.locator("#topics-content [data-topics-section^='facet-']")).toHaveCount(
      allSectionCount,
    );
    // Switch Group by -> frequency persists in URL, Compact density toggles class & survives reload
    await conceptsBar.locator('[data-topics-groupby="frequency"]').click();
    await expect(page).toHaveURL(/[?&]group=frequency/);
    await conceptsBar.locator('[data-topics-density="compact"]').click();
    await expect(page).toHaveURL(/[?&]density=compact/);
    await expect(page.locator("#topics-content .index-card.is-compact").first()).toBeVisible();
    await page.reload();
    await expect(
      page.locator('[data-topics-filter-bar="concepts"] [data-topics-groupby="frequency"]'),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("#topics-content .index-card.is-compact").first()).toBeVisible();

    // Hebrew mode group=nimshal and group=era pills never expose raw snake_case slugs
    await page.goto("/topics/meshalim?group=nimshal");
    const nimshalBar = page.locator('[data-topics-filter-bar="meshalim"]');
    await expect(nimshalBar.locator("[data-topics-filter-pill]").nth(1)).toBeVisible();
    const nimshalLabels = await nimshalBar.locator("[data-topics-filter-pill]").allInnerTexts();
    for (const lbl of nimshalLabels) {
      expect(lbl).not.toMatch(/[a-z]+_[a-z]+/);
    }

    await page.goto("/topics/lineage?group=era");
    const eraBar = page.locator('[data-topics-filter-bar="lineage"]');
    await expect(eraBar.locator("[data-topics-filter-pill]").nth(1)).toBeVisible();
    const eraLabels = await eraBar.locator("[data-topics-filter-pill]").allInnerTexts();
    for (const lbl of eraLabels) {
      expect(lbl).not.toMatch(/[a-z]+_[a-z]+/);
    }

    // /topics/expounders has no raw lowercase "vayeshev" in card metadata
    await page.goto("/topics/expounders");
    await expect(page.locator(".index-card .chip-meta-en").first()).toBeVisible();
    const firstMetaText = await page.locator(".index-card .chip-meta-en").first().innerText();
    expect(firstMetaText).not.toMatch(/\bvayeshev\b/);

    // /topics/lineage directional SVG arrows are unmirrored in English LTR chrome
    await page.goto("/topics/lineage");
    await expect(page.locator(".triad-flow").first()).toBeVisible();
    await page.keyboard.press("l");
    await expect(page.locator(".triad-flow").first()).toHaveAttribute("dir", "ltr");
    const lineageArrow = page.locator(".triad-arrow svg.icon-directional").first();
    await expect(lineageArrow).toBeVisible();
    await expect(lineageArrow).toHaveCSS("transform", "none");
    await page.keyboard.press("l");

    // /themes non-clickable kushya-card does NOT wear cursor:pointer
    await page.goto("/themes");
    const themeQuestion = page.locator(".theme-constellation-card .kushya-card").first();
    await expect(themeQuestion).toBeVisible();
    expect(await themeQuestion.evaluate((el) => getComputedStyle(el).cursor)).not.toBe("pointer");
  });
});
