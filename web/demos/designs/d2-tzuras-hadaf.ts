import type { DemoMaamar, DemoRenderState } from "../shared/demo-core.ts";
import {
  buildSegmentParagraph,
  createSealSvg,
  createSlipController,
  el,
  getDemoSigil,
  getSealStatus,
  initDemoShell,
  intToGematria,
} from "../shared/demo-core.ts";

const stageEl = document.getElementById("d2-stage");
if (!stageEl) {
  throw new Error("Missing #d2-stage mount element");
}
const stage: HTMLElement = stageEl;
const slipCtrl = createSlipController(stage);

function setPairHover(root: HTMLElement, citId: string, on: boolean): void {
  root.querySelectorAll(`[data-cit-id="${citId}"]`).forEach((node) => {
    node.classList.toggle("is-hover", on);
  });
}

function positionEinMishpat(gridEl: HTMLElement, einCol: HTMLElement): void {
  const items = Array.from(einCol.querySelectorAll<HTMLElement>(".d2-em-item"));
  if (window.innerWidth <= 980) {
    for (const item of items) item.style.top = "";
    einCol.style.minHeight = "";
    return;
  }
  const einRect = einCol.getBoundingClientRect();
  let minTop = 34;
  for (const item of items) {
    const cid = item.getAttribute("data-cit-id") || "";
    const anchor = cid ? gridEl.querySelector(`.cit-phrase[data-cit-id="${cid}"]`) : null;
    const desired = anchor ? Math.round(anchor.getBoundingClientRect().top - einRect.top) : minTop;
    const placed = Math.max(minTop, desired);
    item.style.top = `${String(placed)}px`;
    const itemH = Math.max(26, item.offsetHeight + 4);
    minTop = placed + itemH;
  }
  einCol.style.minHeight = `${String(Math.max(minTop + 20, 400))}px`;
}

function renderDaf(maamar: DemoMaamar, { showNikud }: DemoRenderState): void {
  slipCtrl.close();
  stage.textContent = "";

  const head = el("header", { class: "d2-daf-head" }, [
    el(
      "div",
      { class: "d2-folio-tag" },
      `דף לימוד · ${maamar.section_title_he || ""} · ${maamar.year_he || ""}`,
    ),
    el("h1", { class: "d2-title", dir: "rtl" }, maamar.title?.header_he || ""),
    maamar.title?.dibur_hamatchil_he
      ? el("p", { class: "d2-dh", dir: "rtl" }, `ד״ה ${maamar.title.dibur_hamatchil_he}`)
      : null,
  ]);
  stage.appendChild(head);

  const einCol = el("aside", { class: "d2-col-ein", "aria-label": "עין משפט — מראי מקומות" }, [
    el("div", { class: "d2-col-caption" }, "עין משפט · מראי מקומות"),
  ]);
  const makorCol = el("article", { class: "d2-col-makor", "aria-label": "גוף השם משמואל" });
  const biurCol = el("aside", { class: "d2-col-biur", "aria-label": "ביאור ומהלך" }, [
    el("div", { class: "d2-col-caption" }, "רש״י · ביאור ומהלך"),
  ]);

  if (maamar.mavo?.summary_he) {
    biurCol.appendChild(
      el("div", { class: "d2-biur-item", dir: "rtl" }, [
        el("div", { class: "d2-biur-head" }, "פתיחה"),
        el("div", null, maamar.mavo.summary_he),
      ]),
    );
  }

  const grid = el("div", { class: "d2-grid" }, [einCol, makorCol, biurCol]);
  stage.appendChild(grid);

  const allCits = maamar.citations ?? [];

  (maamar.segments ?? []).forEach((seg) => {
    if (seg.discourse_role === "year_header" && (seg.source_raw || "").length < 40) return;
    const gem = intToGematria(seg.seg_index);
    const segWrap = el("section", { class: "d2-seg-wrap", "data-seg": seg.seg_index }, [
      el("div", { class: "d2-seg-badge" }, `אות ${gem}`),
    ]);

    const p = buildSegmentParagraph(seg, allCits, {
      showNikud,
      sigilMode: "letter",
      onCitationClick: (anchorEl, cit) => {
        slipCtrl.open(anchorEl, cit, maamar);
      },
      onCitationHover: (cid, on) => {
        setPairHover(grid, cid, on);
      },
    });
    segWrap.appendChild(p);
    makorCol.appendChild(segWrap);

    if (seg.step_he) {
      biurCol.appendChild(
        el("div", { class: "d2-biur-item", dir: "rtl" }, [
          el("div", { class: "d2-biur-head" }, `אות ${gem}`),
          el("div", null, seg.step_he),
        ]),
      );
    }

    const segCits = allCits.filter((c) => c.seg_index === seg.seg_index && Boolean(c.source_anchor));
    segCits.forEach((cit) => {
      const refUi = cit.display_ref_he || cit.sefaria_ref || "";
      const sigil = getDemoSigil(cit);
      const emBtn = el(
        "div",
        {
          class: "d2-em-item",
          role: "button",
          tabindex: "0",
          "data-cit-id": cit.citation_id,
          "aria-label": `${sigil} ${refUi}`,
          onClick: (ev: Event) => {
            ev.stopPropagation();
            const inlineAnchor = makorCol.querySelector<HTMLElement>(
              `.cit-phrase[data-cit-id="${cit.citation_id}"]`,
            );
            if (inlineAnchor) slipCtrl.open(inlineAnchor, cit, maamar);
          },
          onMouseenter: () => {
            setPairHover(grid, cit.citation_id, true);
          },
          onMouseleave: () => {
            setPairHover(grid, cit.citation_id, false);
          },
        },
        [
          el("span", { class: "d2-em-sig" }, sigil),
          el("span", { class: "d2-em-ref", dir: "rtl" }, refUi),
          createSealSvg(getSealStatus(cit), 12),
        ],
      );
      einCol.appendChild(emBtn);
    });
  });

  requestAnimationFrame(() => {
    positionEinMishpat(grid, einCol);
  });
}

window.addEventListener("resize", () => {
  const g = stage.querySelector<HTMLElement>(".d2-grid");
  const e = stage.querySelector<HTMLElement>(".d2-col-ein");
  if (g && e) positionEinMishpat(g, e);
});

void initDemoShell("d2", renderDaf);
