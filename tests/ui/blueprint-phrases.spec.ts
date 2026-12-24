import { FIRST_MAAMAR_ID, loadMaamar } from "./corpus.ts";
import { expect, test, waitForReaderReady } from "./fixtures.ts";

const firstMaamar = loadMaamar(FIRST_MAAMAR_ID);

test.describe("WP3 Intra-Paragraph Phrase-Level Argument Blueprint UI", () => {
  test("renders phrase-level sub-moves, CSS Custom Highlights, Spine Skim dimming, RTL zone rail, mobile stepper, and #p2-m1 deep links", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    // Open Argument Blueprint
    const toggleBtn = page.locator("#btn-toggle-blueprint");
    await expect(toggleBtn).toBeVisible();
    await toggleBtn.click();

    const bpPanel = page.locator(".argument-blueprint");
    await expect(bpPanel).toBeVisible();

    const firstStepBtn = bpPanel.locator("[data-blueprint-step]").first();
    await expect(firstStepBtn).toBeVisible();
    const firstStepId = await firstStepBtn.getAttribute("data-blueprint-step");
    expect(firstStepId).toMatch(/^p[1-9]\d*-m[1-9]\d*$/);

    // RTL right-margin zone rail renders non-empty vertical bars
    const railBar = page.locator("[data-bp-rail-step]").first();
    await expect(railBar).toBeVisible();

    // Hovering a blueprint node lights up CSS Custom Highlight `bp-keystone` without scrolling
    const scrollBeforeHover = await page.evaluate(() => window.scrollY);
    await firstStepBtn.hover();
    const hasKeystoneOnHover = await page.evaluate(() => {
      const reg = (
        globalThis as unknown as {
          CSS?: { highlights?: { has(k: string): boolean } };
        }
      ).CSS?.highlights;
      return Boolean(reg?.has("bp-keystone"));
    });
    expect(hasKeystoneOnHover).toBe(true);
    const scrollAfterHover = await page.evaluate(() => window.scrollY);
    expect(scrollAfterHover).toBe(scrollBeforeHover);

    // Spine Skim ("ראשי פרקים בפנים") dims surrounding prose and highlights keystone spine
    const skimBtn = bpPanel.locator('[data-blueprint-spine-skim="1"]');
    await expect(skimBtn).toBeVisible();
    await skimBtn.click();
    await expect(skimBtn).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".segments-stream.is-spine-skim")).toBeVisible();
    await skimBtn.click();
    await expect(skimBtn).toHaveAttribute("aria-pressed", "false");

    // Clicking a step updates URL hash (#p2-m1) and activates docked Argument Stepper
    await firstStepBtn.click();
    await expect
      .poll(() => new URL(page.url()).hash)
      .toBe(`#${firstStepId ?? ""}`);

    const stepper = bpPanel.locator('[data-blueprint-stepper="1"]');
    await expect(stepper).toBeVisible();
    const nextBtn = stepper.locator('[data-blueprint-stepper-next="1"]');
    await expect(nextBtn).toBeEnabled();
    await nextBtn.click();
    await expect
      .poll(() => new URL(page.url()).hash)
      .not.toBe(`#${firstStepId ?? ""}`);

    // Direct navigation with `#p2-m1` deep-link hash auto-opens blueprint and focuses p2-m1
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}#p2-m1`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await expect(page.locator(".argument-blueprint")).toBeVisible();
    await expect(
      page.locator('.argument-blueprint [data-blueprint-step="p2-m1"]'),
    ).toHaveClass(/is-active/);
  });

  test("respects Kinyan active-recall veil on Yesod and Tirutz blueprint sub-moves", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?mode=kinyan`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    await page.locator("#btn-toggle-blueprint").click();

    const veiledNode = page
      .locator(
        '.argument-blueprint .blueprint-node.is-veiled[data-blueprint-stage="yesod"], .argument-blueprint .blueprint-node.is-veiled[data-blueprint-stage="tirutz"]',
      )
      .first();
    await expect(veiledNode).toBeVisible();
  });
});
