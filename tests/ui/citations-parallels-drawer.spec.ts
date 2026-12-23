import { assertDefined, expect, test, waitForReaderReady } from "./fixtures.ts";
import {
  EXT_PROVIDER_MAAMAR_ID,
  FIRST_MAAMAR_ID,
  RICH_MAAMAR_ID,
  VAGUE_ATTR_MAAMAR_ID,
  flatToc,
  loadMaamar,
} from "./corpus.ts";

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
    const supLink = seg2.getByRole("link", { name: "1", exact: true });
    await supLink.scrollIntoViewIfNeeded();
    await supLink.click();
    await expect(page).toHaveURL(/footnote=1/);

    const drawer = page.getByRole("dialog", { name: /עיין בפנים: בראשית ב׳:א׳/ });
    await expect(drawer).toBeVisible({ timeout: 15_000 });
    const firstCitExcerpt = assertDefined(
      firstMaamar.citations?.[0]?.canonical_excerpt_he,
      "firstMaamar.citations[0].canonical_excerpt_he",
    );
    await expect(drawer.getByText(firstCitExcerpt)).toBeVisible();
    await expect(
      drawer.getByRole("link", { name: "פתח את הפרק המלא בספריא" }),
    ).toHaveAttribute("target", "_blank");
    const supBox = assertDefined(await supLink.boundingBox(), "supBox");
    const slipBox = assertDefined(await drawer.boundingBox(), "slipBox");
    expect(slipBox.y).toBeGreaterThanOrEqual(supBox.y + supBox.height - 8);

    // Resize handle and bottom edge sit in their own rail with zero overlap over any slip button
    const overlapCount = await drawer.evaluate((el) => {
      const handles = Array.from(
        el.querySelectorAll('[data-slip-resize="1"], [data-slip-resize-y="1"]'),
      );
      const btns = Array.from(el.querySelectorAll("button, a")).filter(
        (b) => !handles.includes(b) && b.getBoundingClientRect().width > 0,
      );
      let overlaps = 0;
      for (const h of handles) {
        const hr = h.getBoundingClientRect();
        for (const b of btns) {
          const br = b.getBoundingClientRect();
          const ix = Math.max(0, Math.min(hr.right, br.right) - Math.max(hr.left, br.left));
          const iy = Math.max(0, Math.min(hr.bottom, br.bottom) - Math.max(hr.top, br.top));
          if (ix > 0.5 && iy > 0.5) overlaps += 1;
        }
      }
      return overlaps;
    });
    expect(overlapCount).toBe(0);

    // Layer 2: Verification & Attribution metadata lives inside tabs, keeping Layer 1 pure
    await expect(drawer.getByText(/לשון הציטוט בשם משמואל/)).toBeHidden();
    await drawer.getByRole("tab", { name: "אימות" }).click();
    await expect(drawer.getByText(/לשון הציטוט בשם משמואל/)).toBeVisible();
    await expect(drawer.getByText(/דיוק מילולי: ”ויכלו מלשון התכללות“/)).toBeVisible();
    await expect(drawer.getByText("מקור ורישיון:")).toBeVisible();
    await expect(drawer.getByText(/אומת בהשוואה מילולית|אומת ע״י בודק עיוור/)).toBeVisible();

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

  test("renders non-Sefaria Otzaria citation attribution and link", async ({ page }) => {
    const extCits = extMaamar.citations ?? [];
    const otzariaIdx =
      extCits.findIndex(
        (c) =>
          c.source_provider === "otzaria" &&
          Boolean(c.source_url) &&
          Boolean((c.source_license || "").trim() || (c.source_version_title || "").trim()),
      ) + 1;
    expect(otzariaIdx).toBeGreaterThan(0);
    const otzariaCit = assertDefined(extCits[otzariaIdx - 1], "otzariaCit");
    const otzariaRef = assertDefined(otzariaCit.display_ref_he, "otzariaCit.display_ref_he");
    const escapedRef = otzariaRef.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

    await page.goto(`/maamar/${EXT_PROVIDER_MAAMAR_ID}`);
    await waitForReaderReady(page, extMaamar.title.header_he);

    const hearot = page.getByRole("region", { name: "הערות ומראי מקומות" });
    await hearot.getByRole("link", { name: new RegExp(`${escapedRef}.*אוצריא`) }).click();

    const drawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(drawer).toBeVisible({ timeout: 15_000 });
    await expect(drawer.getByRole("link", { name: "פתח את המקור ב-אוצריא" })).toBeVisible();
    await drawer.getByRole("tab", { name: "אימות" }).click();
    await expect(drawer.getByText("אוצריא").first()).toBeVisible();
    await expect(drawer.getByText("מקור ורישיון:")).toBeVisible();
  });

  test("renders dedicated Unavailable Source drawer with catalog metadata and search links", async ({
    page,
  }) => {
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const hearot = page.getByRole("region", { name: "הערות ומראי מקומות" });
    await expect(hearot.getByText("טקסט אינו זמין").first()).toBeVisible();

    const firstCits = firstMaamar.citations ?? [];
    const maharalIdx =
      firstCits.findIndex(
        (c) => c.source_text_available === false && Boolean(c.display_ref_he?.includes('מהר"ל')),
      ) + 1;
    expect(maharalIdx).toBeGreaterThan(0);

    await hearot
      .getByRole("link", { name: new RegExp(`${String(maharalIdx)}\\..*מהר"ל מפראג`) })
      .click();
    await expect(page).toHaveURL(new RegExp(`footnote=${String(maharalIdx)}`));

    const drawer = page.getByRole("dialog", {
      name: /מקור חסר טקסט מלא: מהר"ל מפראג/,
    });
    await expect(drawer).toBeVisible({ timeout: 15_000 });
    await expect(drawer.getByText("טקסט המקור אינו זמין במהדורה דיגיטלית.")).toBeVisible();
    await drawer.getByRole("tab", { name: "חיפוש" }).click();
    await expect(drawer.getByText("מזהה לתיקון (Catalog ID):")).toBeVisible();
    await expect(drawer.getByText("מאגרים שנבדקו אוטומטית:")).toBeVisible();
    await expect(drawer.getByRole("link", { name: /חפש בספריא/ })).toBeVisible();
    await expect(drawer.getByRole("link", { name: /חפש בוויקיטקסט/ })).toBeVisible();
    await expect(drawer.getByRole("link", { name: /חפש בהיברובוקס/ })).toBeVisible();
  });

  test("navigates multi-hop citation chains inside drawer and displays vague attribution notes", async ({
    page,
  }) => {
    const richCits = richMaamar.citations ?? [];
    const childIdx =
      richCits.findIndex(
        (c) =>
          (c.cited_via ?? []).some((v) =>
            richCits.some((p) => p.citation_id === v.citation_id),
          ),
      ) + 1;
    expect(childIdx).toBeGreaterThan(0);
    const childCit = assertDefined(richCits[childIdx - 1], "childCit");
    const childRefHe = assertDefined(childCit.display_ref_he, "childCit.display_ref_he");
    const viaEntry = assertDefined(
      (childCit.cited_via ?? []).find((v) =>
        richCits.some((p) => p.citation_id === v.citation_id),
      ),
      "viaEntry",
    );
    const viaDisplayHe = assertDefined(viaEntry.display_he, "viaEntry.display_he");
    const parentIdx = richCits.findIndex((c) => c.citation_id === viaEntry.citation_id) + 1;
    expect(parentIdx).toBeGreaterThan(0);
    const parentCit = assertDefined(richCits[parentIdx - 1], "parentCit");
    const parentRefHe = assertDefined(parentCit.display_ref_he, "parentCit.display_ref_he");

    await page.goto(`/maamar/${RICH_MAAMAR_ID}?footnote=${String(childIdx)}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const childDrawer = page.getByRole("dialog", {
      name: new RegExp(`עיין בפנים: ${childRefHe}`),
    });
    await expect(childDrawer).toBeVisible();
    await childDrawer.getByRole("tab", { name: "אימות" }).click();
    await expect(childDrawer.getByRole("tabpanel")).not.toContainText("מובא דרך:");

    // Click interactive header chainCrumb link -> jumps to intermediary citation footnote
    await childDrawer.getByRole("link", { name: `(${viaDisplayHe})`, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`footnote=${String(parentIdx)}`));

    const parentDrawer = page.getByRole("dialog", {
      name: new RegExp(`עיין בפנים: ${parentRefHe}`),
    });
    await expect(parentDrawer).toBeVisible();
    await parentDrawer.getByRole("tab", { name: "אימות" }).click();
    await expect(parentDrawer.getByText("מקורות פנימיים בקישור זה:")).toBeVisible();
    await expect(
      parentDrawer.getByRole("link", { name: childRefHe, exact: true }),
    ).toBeVisible();

    // Vague attribution note on VAGUE_ATTR_MAAMAR_ID
    const vagueCits = vagueMaamar.citations ?? [];
    const vagueIdx =
      vagueCits.findIndex((c) => Boolean((c.attribution_note_he || "").trim())) + 1;
    expect(vagueIdx).toBeGreaterThan(0);
    const vagueCit = assertDefined(vagueCits[vagueIdx - 1], "vagueCit");
    const vagueAttrNote = assertDefined(vagueCit.attribution_note_he, "attribution_note_he");

    await page.goto(`/maamar/${VAGUE_ATTR_MAAMAR_ID}?footnote=${String(vagueIdx)}`);
    await waitForReaderReady(page, vagueMaamar.title.header_he);
    const vagueDrawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(vagueDrawer).toBeVisible();
    await vagueDrawer.getByRole("tab", { name: "אימות" }).click();
    await expect(vagueDrawer.getByText("זיהוי המקור:")).toBeVisible();
    await expect(vagueDrawer.getByText(vagueAttrNote)).toBeVisible();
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
      iyunim.getByText("שלשלת המסירה (שורש ← אבני נזר ← שם משמואל)"),
    ).toBeVisible();

    // Stream filtering
    const allFilter = iyunim.getByRole("button", { name: "הכל (3)" });
    const kotzkFilter = iyunim.getByRole("button", {
      name: "קוצק – גור – פשיסחא",
    });
    const sefatEmetCardText = 'שפת אמת, בראשית, וישב תרל"ו';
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

    // Open Blind Audit Drawer -> prev/next citation arrows hidden & supports side-by-side docking
    await iyunim.getByRole("link", { name: /דו״ח משגיח עיוור/ }).first().click();
    const auditDrawer = page.getByRole("dialog", {
      name: "דו״ח אימות עיוור (Context-Free Mashgiach)",
    });
    await expect(auditDrawer).toBeVisible();
    await expect(page).toHaveURL(/audit=/);
    await expect(auditDrawer.getByRole("button", { name: "מראה מקום הבא" })).toBeHidden();
    await expect(auditDrawer.getByRole("button", { name: "מראה מקום קודם" })).toBeHidden();
    await expect(auditDrawer.getByText("ניקוד המשגיח העיוור:")).toBeVisible();

    const dockBtn = auditDrawer.getByRole("button", { name: "הצמד חלונית לצד הדף" });
    await dockBtn.click();
    await expect(dockBtn).toHaveAttribute("aria-pressed", "true");

    // Clicking a reader control while docked does NOT dismiss the audit drawer
    await page.keyboard.press("n");
    await expect(auditDrawer).toBeVisible();

    // Docked state persists across reload
    await page.reload();
    await waitForReaderReady(page, richMaamar.title.header_he);
    await expect(auditDrawer).toBeVisible();
    await expect(dockBtn).toHaveAttribute("aria-pressed", "true");
    await dockBtn.click();
    await auditDrawer.getByRole("button", { name: "סגור" }).click();
    await expect(auditDrawer).toBeHidden();

    // Open Tier 2 Ayen Od link -> Parallel slip with citation arrows hidden
    const seg7 = page.getByRole("region", { name: "אות ז׳" });
    await seg7.getByRole("link", { name: /שם משמואל, משפטים/ }).click();
    const parDrawer = page.getByRole("dialog", {
      name: /עיין עוד והשוואה:/,
    });
    await expect(parDrawer).toBeVisible();
    await expect(page).toHaveURL(/parallel=/);
    await expect(parDrawer.getByRole("button", { name: "מראה מקום הבא" })).toBeHidden();
    await parDrawer.getByRole("button", { name: "סגור" }).click();

    // Open verified citation slip in אות ב׳
    const seg2VerifiedIdx =
      (richMaamar.citations ?? []).findIndex(
        (c) => c.seg_index === 2 && c.source_text_available !== false,
      ) + 1;
    expect(seg2VerifiedIdx).toBeGreaterThan(0);

    await page
      .getByRole("region", { name: "אות ב׳" })
      .getByRole("link", { name: String(seg2VerifiedIdx), exact: true })
      .first()
      .click();
    const citDrawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(citDrawer).toBeVisible();

    // Internal cross-sefer navigation inside Iyunim
    await citDrawer.getByRole("button", { name: "סגור" }).click();
    await iyunim.getByRole("link", { name: "פתח מאמר זה בשם משמואל ←" }).click();
    await expect(page).toHaveURL(/\/maamar\/vayeshev-5681-01$/);
  });

  test("separates adjacent citation superscripts, supports extra_anchor excerpts, highlights vocalized diyuk, and opens inline self-refs", async ({
    page,
  }) => {
    const m5673 = loadMaamar("vayeshev-5673-04");
    await page.goto("/maamar/vayeshev-5673-04");
    await waitForReaderReady(page, m5673.title.header_he);

    // Adjacent citation superscripts must remain separated (never concatenated like "1314")
    const mainText = await page.getByRole("article").innerText();
    expect(mainText).not.toMatch(/לכלא פשע ולהתם חטאת1\d{3}/);

    // Per-anchor excerpt on extra_anchors (Bereshit Rabbah 44:21 -> ר' יודן / רב הונא)
    const stripNk = (s: string | null | undefined): string =>
      (s || "").replace(/[\u0591-\u05C7]/g, "");
    const m5673Cits = m5673.citations ?? [];
    const br44Idx =
      m5673Cits.findIndex(
        (c) =>
          c.sefaria_ref === "Bereshit Rabbah 44:21" &&
          (c.extra_anchors ?? []).some(
            (ea) => Boolean(ea.excerpt_he) && stripNk(ea.excerpt_he).includes("רב הונא"),
          ),
      ) + 1;
    // Optional fixture guard: vayeshev-5673-04 may omit this extra_anchor depending on corpus state.
    // eslint-disable-next-line playwright/no-conditional-in-test
    if (br44Idx > 0) {
      const brCit = assertDefined(m5673Cits[br44Idx - 1], "brCit");
      const aIdx =
        (brCit.extra_anchors ?? []).findIndex(
          (ea) => Boolean(ea.excerpt_he) && stripNk(ea.excerpt_he).includes("רב הונא"),
        ) + 1;
      await page.goto(
        `/maamar/vayeshev-5673-04?footnote=${String(br44Idx)}&anchor=${String(aIdx)}`,
      );
      const brDrawer = page.getByRole("dialog", { name: /עיין בפנים: בראשית רבה/ });
      // eslint-disable-next-line playwright/no-conditional-expect
      await expect(brDrawer).toBeVisible();
      // eslint-disable-next-line playwright/no-conditional-expect
      await expect(brDrawer.getByText(/רַב הוּנָא|רב הונא/)).toBeVisible();
    }

    // No bogus Textual Variant on Rashi Gen 37:14:1
    const rashiIdx =
      m5673Cits.findIndex((c) => c.sefaria_ref === "Rashi on Genesis 37:14:1") + 1;
    expect(rashiIdx).toBeGreaterThan(0);
    await page.goto(`/maamar/vayeshev-5673-04?footnote=${String(rashiIdx)}`);
    const rashiDrawer = page.getByRole("dialog", { name: /עיין בפנים: רש["״]י/ });
    await expect(rashiDrawer).toBeVisible();
    await expect(rashiDrawer.getByText("הערת נוסח ודיוק:")).toBeHidden();

    // Nikud-insensitive <mark> highlight inside vocalized Genesis 2:1 excerpt
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?footnote=1`);
    await waitForReaderReady(page, firstMaamar.title.header_he);
    const firstDrawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(firstDrawer).toBeVisible();
    const markEl = firstDrawer.locator("mark").first();
    await expect(markEl).toBeVisible();
    expect(stripNk(await markEl.innerText())).toContain("ויכלו");

    // Inline author self-reference link (כבר ביארנו / כבר דברנו / במק"א):
    // All self-ref links open the summary popup/drawer consistently; assembled targets
    // show their title + summary and link to the relevant paragraph.
    const allWithSelfRefs = flatToc
      .map((e) => loadMaamar(e.maamar_id))
      .filter((m) => (m.self_refs ?? []).length > 0);
    const assembledSrMaamar = assertDefined(
      allWithSelfRefs.find((m) =>
        (m.self_refs ?? []).some(
          (sr) =>
            Boolean(sr.target_maamar_id) &&
            flatToc.some((e) => e.maamar_id === sr.target_maamar_id),
        ),
      ),
      "assembledSrMaamar",
    );
    const srAssembled = assertDefined(
      (assembledSrMaamar.self_refs ?? []).find(
        (x) =>
          Boolean(x.target_maamar_id) &&
          flatToc.some((e) => e.maamar_id === x.target_maamar_id),
      ),
      "srAssembled",
    );
    const targetMaamarId = assertDefined(srAssembled.target_maamar_id, "target_maamar_id");
    const targetDoc = loadMaamar(targetMaamarId);
    const targetMavoSummary = assertDefined(targetDoc.mavo?.summary_he, "targetDoc.mavo.summary_he");
    await page.goto(`/maamar/${assembledSrMaamar.maamar_id}`);
    await waitForReaderReady(page, assembledSrMaamar.title.header_he);
    const srAssembledLink = page
      .locator(`a.self-ref-link[data-selfref-id="${srAssembled.self_ref_id}"]`)
      .first();
    await srAssembledLink.click();
    await expect(page).toHaveURL(
      new RegExp(
        `/maamar/${assembledSrMaamar.maamar_id}(?:/\\d+)?\\?.*selfref=${srAssembled.self_ref_id}`,
      ),
    );
    const srAssembledDrawer = page.getByRole("dialog", { name: /הפניה עצמית בספר:/ });
    await expect(srAssembledDrawer).toBeVisible();
    await expect(srAssembledDrawer.getByText(targetDoc.title.header_he)).toBeVisible();
    await expect(srAssembledDrawer.getByText(targetMavoSummary.slice(0, 40))).toBeVisible();
    const targetSeg = srAssembled.target_seg_index ?? 1;
    const paraLink = srAssembledDrawer.getByRole("link", {
      name: /עבור לפסקה הרלוונטית במאמר/,
    });
    await expect(paraLink).toBeVisible();
    await paraLink.click();
    await expect(page).toHaveURL(
      new RegExp(
        `/maamar/${targetMaamarId}(?:/${String(targetSeg)}\\b|\\?.*seg=${String(targetSeg)}\\b)`,
      ),
    );

    const unassembledSrMaamar = assertDefined(
      allWithSelfRefs.find((m) =>
        (m.self_refs ?? []).some(
          (sr) =>
            !sr.target_maamar_id || !flatToc.some((e) => e.maamar_id === sr.target_maamar_id),
        ),
      ),
      "unassembledSrMaamar",
    );
    const srUnassembled = assertDefined(
      (unassembledSrMaamar.self_refs ?? []).find(
        (x) =>
          !x.target_maamar_id || !flatToc.some((e) => e.maamar_id === x.target_maamar_id),
      ),
      "srUnassembled",
    );
    const unassembledExcerpt = assertDefined(
      srUnassembled.target_excerpt_he,
      "srUnassembled.target_excerpt_he",
    );
    await page.goto(`/maamar/${unassembledSrMaamar.maamar_id}`);
    await waitForReaderReady(page, unassembledSrMaamar.title.header_he);
    const srUnassembledLink = page
      .locator(`a.self-ref-link[data-selfref-id="${srUnassembled.self_ref_id}"]`)
      .first();
    await srUnassembledLink.click();
    const srUnassembledDrawer = page.getByRole("dialog", { name: /הפניה עצמית בספר:/ });
    await expect(srUnassembledDrawer).toBeVisible();
    await expect(
      srUnassembledDrawer.getByText(unassembledExcerpt.trim().slice(0, 36)),
    ).toBeVisible();
  });

  test("highlights quoted phrase in longer citations and composes quote + diyuk marks without breaking text", async ({
    page,
  }) => {
    const stripNk = (s: string | null | undefined): string =>
      (s || "")
        .replace(/[\u0591-\u05BD\u05BF\u05C1-\u05C2\u05C4-\u05C7]/g, "")
        .replace(/\u05BE/g, " ");

    // Longer citation without diyuk: vayeshev-5680-01 footnote=3 (Bereshit Rabbah 84:18)
    const richCits = richMaamar.citations ?? [];
    const brCitIdx = richCits.findIndex(
      (c) => c.citation_id === "cit-vayeshev-5680-01-s02-02",
    );
    expect(brCitIdx).toBeGreaterThanOrEqual(0);
    const brExcerpt = assertDefined(
      richCits[brCitIdx]?.canonical_excerpt_he,
      "richCits[brCitIdx].canonical_excerpt_he",
    );
    await page.goto(`/maamar/${RICH_MAAMAR_ID}?footnote=${String(brCitIdx + 1)}`);
    await waitForReaderReady(page, richMaamar.title.header_he);

    const richDrawer = page.getByRole("dialog", {
      name: /עיין בפנים: בראשית רבה פ״ד:י״ח/,
    });
    await expect(richDrawer).toBeVisible({ timeout: 15_000 });
    await expect(richDrawer.getByText(brExcerpt)).toBeVisible();

    const quoteMarks = richDrawer.locator("mark");
    await expect(quoteMarks).toHaveCount(1);
    await expect(quoteMarks.first()).toBeVisible();
    const quoteText = stripNk(await quoteMarks.first().innerText());
    expect(quoteText).toContain("כשרצית נתת בלבם לאהב");
    expect(quoteText).not.toContain("אתם מכרתם");

    // Longer citation with BOTH quoted phrase and nested verbal diyuk: chanukah-5673-02 footnote=1
    const c5673 = loadMaamar("chanukah-5673-02");
    await page.goto("/maamar/chanukah-5673-02?footnote=1");
    await waitForReaderReady(page, c5673.title.header_he);

    const alDrawer = page.getByRole("dialog", {
      name: /עיין בפנים: סידור אשכנז ז׳/,
    });
    await expect(alDrawer).toBeVisible({ timeout: 15_000 });
    const alExcerpt = assertDefined(
      c5673.citations?.[0]?.canonical_excerpt_he,
      "c5673.citations[0].canonical_excerpt_he",
    );
    await expect(alDrawer.getByText(alExcerpt)).toBeVisible();

    const composedMarks = alDrawer.locator("mark");
    expect(await composedMarks.count()).toBeGreaterThanOrEqual(2);
    await expect(composedMarks.first()).toBeVisible();
    const composedText = stripNk((await composedMarks.allInnerTexts()).join(" "));
    expect(composedText).toContain("רבת את ריבם");
    expect(composedText).toContain("דנת את דינם");
    expect(composedText).not.toContain("גבורים ביד חלשים");

    // Precomputed quote + upgraded diyuk highlight on Rashi Gen 37:14:1 (vayeshev-5673-04 footnote=2)
    const v5673 = loadMaamar("vayeshev-5673-04");
    await page.goto("/maamar/vayeshev-5673-04?footnote=2");
    await waitForReaderReady(page, v5673.title.header_he);

    const rashiDrawer = page.getByRole("dialog", {
      name: /עיין בפנים: רש["״]י על בראשית ל״ז:י״ד:א׳/,
    });
    await expect(rashiDrawer).toBeVisible({ timeout: 15_000 });
    const rashiExcerpt = assertDefined(
      v5673.citations?.[1]?.canonical_excerpt_he,
      "v5673.citations[1].canonical_excerpt_he",
    );
    await expect(rashiDrawer.getByText(rashiExcerpt)).toBeVisible();

    const rashiMarks = rashiDrawer.locator("mark");
    expect(await rashiMarks.count()).toBeGreaterThanOrEqual(2);
    const rashiDiyukText = stripNk(await rashiMarks.first().innerText());
    expect(rashiDiyukText).toContain("מעצה עמקה");
    const rashiAllMarks = stripNk((await rashiMarks.allInnerTexts()).join(""));
    expect(rashiAllMarks).toContain("כי גר יהיה זרעך");
    expect(rashiAllMarks).not.toContain("והלא חברון בהר");

    // Semantic paraphrase precomputed via 1-wave flash pass: Yerushalmi Megillah 1:5:4
    const ch5672 = loadMaamar("chanukah-5672-04");
    const yerIdx =
      (ch5672.citations ?? []).findIndex(
        (c) => c.citation_id === "cit-chanukah-5672-04-s02-16",
      ) + 1;
    expect(yerIdx).toBeGreaterThan(0);
    await page.goto(`/maamar/chanukah-5672-04?footnote=${String(yerIdx)}`);
    await waitForReaderReady(page, ch5672.title.header_he);

    const yerDrawer = page.getByRole("dialog", {
      name: /עיין בפנים: ירושלמי מגילה א׳:ה׳:ד׳/,
    });
    await expect(yerDrawer).toBeVisible({ timeout: 15_000 });
    const yerMarks = yerDrawer.locator("mark");
    await expect(yerMarks).toHaveCount(1);
    const yerMarkText = stripNk(await yerMarks.first().innerText());
    expect(yerMarkText).toContain("המגילה הזאת נאמרה למשה מסיני");
  });

  test("renders multi-witness collective sources and cross-year motif navigation, keeping Hebrew RTL in EN mode", async ({
    page,
  }) => {
    const ch5672 = loadMaamar("chanukah-5672-04");
    const ch5672Cits = ch5672.citations ?? [];
    const colIdx =
      ch5672Cits.findIndex((c) => c.citation_id === "cit-vag-chanukah-5672-04-02-006") + 1;
    expect(colIdx).toBeGreaterThan(0);

    await page.goto(`/maamar/chanukah-5672-04?footnote=${String(colIdx)}`);
    await waitForReaderReady(page, ch5672.title.header_he);

    const drawer = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(drawer).toBeVisible({ timeout: 15_000 });
    await drawer.getByRole("tab", { name: /עדים \(\d+\)/ }).click();

    const firstSummary = drawer.getByText("הצג לשון המקור").first();
    await expect(firstSummary).toBeVisible();
    await firstSummary.click();
    await expect(drawer.locator("details[open]").first()).toBeVisible();

    // Switch interface to EN mode in-place -> Hebrew witness refs stay dir="rtl"
    await page.keyboard.press("l");
    const enDialog = page.getByRole("dialog");
    await expect(enDialog.getByRole("tab", { name: /Witnesses \(\d+\)/ })).toBeVisible();
    const witnessRefHe = assertDefined(
      ch5672Cits[colIdx - 1]?.collective_witnesses?.[0]?.display_ref_he,
      "witness.display_ref_he",
    );
    const heRefEl = enDialog.getByText(witnessRefHe).first();
    await expect(heRefEl).toHaveAttribute("dir", "rtl");

    // Switch back to Hebrew and test In Shem MiShmuel cross-year motif link -> chanukah-5673-04
    await page.keyboard.press("l");
    await drawer.getByRole("tab", { name: /בשם משמואל \(\d+\)/ }).click();
    const crossYearLink = drawer.locator('a[href*="chanukah-5673-04"]').first();
    await expect(crossYearLink).toBeVisible();
    await crossYearLink.click();
    await expect(page).toHaveURL(/\/maamar\/chanukah-5673-04/);
    await waitForReaderReady(page);
  });

  test("fixes EN chevron orientation, highlights entire multi-slice citation spans, stacks nested footnotes above previous, and expands In Sefer snippets", async ({
    page,
  }) => {
    // 1. EN Prev/Next chevron orientation: directional icons inside dir="ltr" must NOT be flipped by html[dir="rtl"]
    await page.goto(`/maamar/${FIRST_MAAMAR_ID}?footnote=1`);
    await waitForReaderReady(page, firstMaamar.title.header_he);

    const heSlip = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(heSlip).toBeVisible({ timeout: 15_000 });
    const hePrevTransform = await heSlip
      .getByRole("button", { name: "מראה מקום קודם" })
      .locator("svg")
      .evaluate((el) => getComputedStyle(el).transform);
    expect(hePrevTransform).not.toBe("none");

    await page.keyboard.press("l");
    const enSlip = page.getByRole("dialog");
    const enPrevSvg = enSlip.getByRole("button", { name: "Previous Citation" }).locator("svg");
    const enNextSvg = enSlip.getByRole("button", { name: "Next Citation" }).locator("svg");
    await expect
      .poll(() => enPrevSvg.evaluate((el) => getComputedStyle(el).transform))
      .toBe("none");
    await expect
      .poll(() => enNextSvg.evaluate((el) => getComputedStyle(el).transform))
      .toBe("none");
    const enPrevBox = assertDefined(
      await enSlip.getByRole("button", { name: "Previous Citation" }).boundingBox(),
      "enPrevBox",
    );
    const enNextBox = assertDefined(
      await enSlip.getByRole("button", { name: "Next Citation" }).boundingBox(),
      "enNextBox",
    );
    expect(enPrevBox.x < enNextBox.x).toBe(true);

    // Switch back to Hebrew
    await page.keyboard.press("l");

    // 2. Highlight entire source span across nested/split .cit-phrase slices
    await page.goto(`/maamar/${RICH_MAAMAR_ID}`);
    await waitForReaderReady(page, richMaamar.title.header_he);
    const multiSliceInfo = assertDefined(
      await page.evaluate(() => {
        const counts = new Map<string, number>();
        for (const el of document.querySelectorAll(".cit-phrase")) {
          const ids = (el.getAttribute("data-cit-ids") || "").split(" ").filter(Boolean);
          for (const id of ids) {
            counts.set(id, (counts.get(id) ?? 0) + 1);
          }
        }
        for (const [id, count] of counts.entries()) {
          if (count >= 2) return { id, count };
        }
        return null;
      }),
      "multiSliceInfo",
    );
    const targetCitId = multiSliceInfo.id;
    const firstSlice = page.locator(`.cit-phrase[data-cit-ids~="${targetCitId}"]`).first();
    await firstSlice.scrollIntoViewIfNeeded();
    await firstSlice.click();
    await expect(page.getByRole("dialog", { name: /עיין בפנים:/ })).toBeVisible();
    await expect(
      page.locator(`.cit-phrase[data-cit-ids~="${targetCitId}"].cit-active`),
    ).toHaveCount(multiSliceInfo.count);

    // 3. Nested footnotes stack ABOVE previous one to preserve context
    const richCits = richMaamar.citations ?? [];
    const childIdx =
      richCits.findIndex(
        (c) =>
          (c.cited_via ?? []).some((v) =>
            richCits.some((p) => p.citation_id === v.citation_id),
          ),
      ) + 1;
    expect(childIdx).toBeGreaterThan(0);
    const childCit = assertDefined(richCits[childIdx - 1], "childCit");
    const childRefHe = assertDefined(childCit.display_ref_he, "childCit.display_ref_he");
    const viaEntry = assertDefined(
      (childCit.cited_via ?? []).find((v) =>
        richCits.some((p) => p.citation_id === v.citation_id),
      ),
      "viaEntry",
    );
    const viaDisplayHe = assertDefined(viaEntry.display_he, "viaEntry.display_he");
    const parentCit = assertDefined(
      richCits.find((c) => c.citation_id === viaEntry.citation_id),
      "parentCit",
    );
    const parentRefHe = assertDefined(parentCit.display_ref_he, "parentCit.display_ref_he");

    await page.goto(`/maamar/${RICH_MAAMAR_ID}?footnote=${String(childIdx)}`);
    await waitForReaderReady(page, richMaamar.title.header_he);
    const childSlip = page.getByRole("dialog", {
      name: new RegExp(`עיין בפנים: ${childRefHe}`),
    });
    await expect(childSlip).toBeVisible();
    await childSlip.getByRole("tab", { name: "אימות" }).click();
    await expect(childSlip.getByRole("tabpanel")).not.toContainText("מובא דרך:");
    await childSlip.getByRole("link", { name: `(${viaDisplayHe})`, exact: true }).click();

    const parentSlip = page.getByRole("dialog", {
      name: new RegExp(`עיין בפנים: ${parentRefHe}`),
    });
    await expect(parentSlip).toBeVisible();
    await expect(childSlip).toBeVisible();
    const parentBox = assertDefined(await parentSlip.boundingBox(), "parentBox");
    const childBox = assertDefined(await childSlip.boundingBox(), "childBox");
    expect(parentBox.y < childBox.y).toBe(true);

    // Escape pops the top nested slip back to the previous context slip first
    await page.keyboard.press("Escape");
    await expect(parentSlip).toBeHidden();
    await expect(childSlip).toBeVisible();

    // 4. In Sefer results show an expandable snippet of the relevant part
    const ch5672 = loadMaamar("chanukah-5672-04");
    const colIdx =
      (ch5672.citations ?? []).findIndex(
        (c) => c.citation_id === "cit-vag-chanukah-5672-04-02-006",
      ) + 1;
    await page.goto(`/maamar/chanukah-5672-04?footnote=${String(colIdx)}`);
    await waitForReaderReady(page, ch5672.title.header_he);
    const colSlip = page.getByRole("dialog", { name: /עיין בפנים:/ });
    await expect(colSlip).toBeVisible();
    await colSlip.getByRole("tab", { name: /בשם משמואל \(\d+\)/ }).click();
    const snippetSummary = colSlip.getByText("הצג קטע מהמאמר").first();
    await expect(snippetSummary).toBeVisible();
    await snippetSummary.click();
    await expect(colSlip.locator("details[open]").first()).toBeVisible();
    await expect(colSlip.locator("details[open] mark").first()).toBeVisible({ timeout: 10_000 });
  });

  test("clears stacked slip state after closing or switching away, and shows Cited via / Cites links without prev/next buttons", async ({
    page,
  }) => {
    const miketz = loadMaamar("miketz-5675-01");
    const miketzCits = miketz.citations ?? [];
    const innerIdx = miketzCits.findIndex((c) => (c.cited_via ?? []).length > 0);
    expect(innerIdx).toBeGreaterThanOrEqual(0);
    const innerCit = assertDefined(miketzCits[innerIdx], "innerCit");
    const innerRefHe = assertDefined(innerCit.display_ref_he, "innerCit.display_ref_he");
    const viaEntry = assertDefined(innerCit.cited_via?.[0], "viaEntry");
    const viaDisplayHe = assertDefined(viaEntry.display_he, "viaEntry.display_he");
    const outerIdx = miketzCits.findIndex((c) => c.citation_id === viaEntry.citation_id);
    expect(outerIdx).toBeGreaterThanOrEqual(0);
    const outerCit = assertDefined(miketzCits[outerIdx], "outerCit");
    const innerFn = innerIdx + 1;
    const outerFn = outerIdx + 1;
    const unrelatedIdx = miketzCits.findIndex(
      (c) =>
        c.citation_id !== innerCit.citation_id && c.citation_id !== outerCit.citation_id,
    );
    expect(unrelatedIdx).toBeGreaterThanOrEqual(0);
    const unrelatedFn = unrelatedIdx + 1;

    await page.goto(`/maamar/miketz-5675-01/2?footnote=${String(innerFn)}`);
    await waitForReaderReady(page, miketz.title.header_he);

    // Inner source opens alone
    const dialogs = page.locator('#citation-slip aside[role="dialog"]');
    await expect(dialogs).toHaveCount(1);

    // Click outer source link inside the inner source's card header
    const outerLink = dialogs.first().locator("a", { hasText: viaDisplayHe }).first();
    await expect(outerLink).toBeVisible();
    await outerLink.click();

    // Now both cards are stacked (outer above inner)
    await expect(dialogs).toHaveCount(2);
    const topBox = assertDefined(await dialogs.nth(0).boundingBox(), "topBox");
    const ctxBox = assertDefined(await dialogs.nth(1).boundingBox(), "ctxBox");
    expect(topBox.y < ctxBox.y).toBe(true);

    // Close both using Escape (pops top card first, then closes remaining card)
    await page.keyboard.press("Escape");
    await expect(dialogs).toHaveCount(1);
    await page.keyboard.press("Escape");
    await expect(dialogs).toHaveCount(0);

    // Reopening the outer source directly MUST open only 1 popup (never resurrecting the old inner card)
    await page.goto(`/maamar/miketz-5675-01/2?footnote=${String(outerFn)}`);
    await waitForReaderReady(page, miketz.title.header_he);
    await expect(dialogs).toHaveCount(1);
    // Parent opened directly must still show its child citations inline
    await expect(dialogs.first()).toContainText("מביא:");
    await expect(dialogs.first().locator("a", { hasText: innerRefHe }).first()).toBeVisible();

    // Same regression check via outside-click close after stacking
    await page.goto(`/maamar/miketz-5675-01/2?footnote=${String(innerFn)}`);
    await waitForReaderReady(page, miketz.title.header_he);
    await expect(dialogs).toHaveCount(1);
    await dialogs.first().locator("a", { hasText: viaDisplayHe }).first().click();
    await expect(dialogs).toHaveCount(2);

    // Click outside on the maamar heading to close both at once
    await page.getByRole("heading", { name: miketz.title.header_he }).click();
    await expect(dialogs).toHaveCount(0);

    // Re-click the outer source directly in the text -> MUST open only 1 popup
    const outerSup = page.locator(`.cit-sup[data-cit-id="${outerCit.citation_id}"]`).first();
    await outerSup.scrollIntoViewIfNeeded();
    await outerSup.click();
    await expect(dialogs).toHaveCount(1);

    // Switch directly from stacked pair to an unrelated citation -> stack resets
    await page.goto(`/maamar/miketz-5675-01/2?footnote=${String(innerFn)}`);
    await waitForReaderReady(page, miketz.title.header_he);
    await dialogs.first().locator("a", { hasText: viaDisplayHe }).first().click();
    await expect(dialogs).toHaveCount(2);
    await page.goto(`/maamar/miketz-5675-01/2?footnote=${String(unrelatedFn)}`);
    await waitForReaderReady(page, miketz.title.header_he);
    await expect(dialogs).toHaveCount(1);
    await page.goto(`/maamar/miketz-5675-01/2?footnote=${String(outerFn)}`);
    await waitForReaderReady(page, miketz.title.header_he);
    await expect(dialogs).toHaveCount(1);

    // Verify overlap bar uses "Cited via:" / "Cites:" links with no Prev/Next buttons
    await page.keyboard.press("Escape");
    await expect(dialogs).toHaveCount(0);
    await page.keyboard.press("l"); // EN mode
    const outerPhrase = page
      .locator(
        `.cit-phrase[data-cit-ids~="${outerCit.citation_id}"], .cit-phrase[data-cit-ids~="${innerCit.citation_id}"]`,
      )
      .first();
    await outerPhrase.scrollIntoViewIfNeeded();
    await outerPhrase.click();
    await expect(dialogs).toHaveCount(1);
    const activeSlip = dialogs.first();
    await expect(
      activeSlip.getByRole("button", { name: /Previous overlap|Next overlap/i }),
    ).toHaveCount(0);
    await expect(activeSlip).toContainText(/Cited via:|Cites:/);
    // Verification tab must NOT show "Cited via:"
    await activeSlip.getByRole("tab", { name: "Verification" }).click();
    await expect(activeSlip.getByRole("tabpanel")).not.toContainText("Cited via:");
    // Switch back to Hebrew
    await page.keyboard.press("l");
  });
});
