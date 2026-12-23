import type { DemoMaamar, DemoRenderState } from "../shared/demo-core.ts";
import {
  buildSegmentParagraph,
  createSlipController,
  el,
  initDemoShell,
  intToGematria,
} from "../shared/demo-core.ts";

const stageEl = document.getElementById("d1-stage");
if (!stageEl) {
  throw new Error("Missing #d1-stage mount element");
}
const stage: HTMLElement = stageEl;
const slipCtrl = createSlipController(stage);

function renderCodex(maamar: DemoMaamar, { showNikud }: DemoRenderState): void {
  slipCtrl.close();
  stage.textContent = "";

  const col = el("article", { class: "d1-codex-col" });
  col.appendChild(
    el("div", { class: "d1-folio-meta" }, [
      `${maamar.section_title_he || ""} · ${maamar.year_he || ""} · ${maamar.occasion?.label_he || ""}`,
    ]),
  );
  col.appendChild(el("h1", { class: "d1-title", dir: "rtl" }, maamar.title?.header_he || ""));
  if (maamar.title?.dibur_hamatchil_he) {
    col.appendChild(
      el("p", { class: "d1-dh", dir: "rtl" }, `ד״ה ${maamar.title.dibur_hamatchil_he}`),
    );
  }

  if (maamar.mavo) {
    const mavoEl = el("section", { class: "d1-mavo", "aria-label": "פתח המאמר" }, [
      el("div", { class: "d1-mavo-label" }, "מהלך המאמר"),
      maamar.mavo.summary_he
        ? el("p", { class: "d1-mavo-summary", dir: "rtl" }, maamar.mavo.summary_he)
        : null,
      maamar.mavo.core_yesod?.statement_he
        ? el(
            "p",
            { class: "d1-mavo-yesod", dir: "rtl" },
            `היסוד המרכזי: ${maamar.mavo.core_yesod.statement_he}`,
          )
        : null,
    ]);
    col.appendChild(mavoEl);
  }

  col.appendChild(el("div", { class: "d1-fleuron", "aria-hidden": "true" }, "❧"));

  const allCits = maamar.citations ?? [];
  let citCursor = 0;

  (maamar.segments ?? []).forEach((seg) => {
    if (seg.discourse_role === "year_header" && (seg.source_raw || "").length < 40) {
      col.appendChild(el("div", { class: "d1-year-break", dir: "rtl" }, seg.source_raw || ""));
      return;
    }

    const segCitsCount = allCits.filter((c) => c.seg_index === seg.seg_index).length;
    const secEl = el("section", {
      class: "d1-segment",
      "data-seg": seg.seg_index,
      "aria-label": `אות ${intToGematria(seg.seg_index)}`,
    });

    secEl.appendChild(
      el("div", { class: "d1-seg-header" }, [
        el("span", { class: "d1-seg-letter" }, intToGematria(seg.seg_index)),
        seg.discourse_role ? el("span", { class: "d1-seg-role" }, seg.discourse_role) : null,
      ]),
    );

    secEl.appendChild(
      buildSegmentParagraph(seg, allCits, {
        showNikud,
        sigilMode: "numeric",
        startSigilIndex: citCursor,
        onCitationClick: (anchorEl, cit) => {
          slipCtrl.open(anchorEl, cit, maamar);
        },
      }),
    );
    citCursor += segCitsCount;

    if (seg.step_he) {
      const shoulder = el(
        "aside",
        { class: "d1-shoulder", dir: "rtl", id: `d1-shoulder-${String(seg.seg_index)}` },
        seg.step_he,
      );
      const mobileBtn = el(
        "button",
        {
          type: "button",
          class: "d1-shoulder-toggle",
          onClick: () => {
            const isHid = shoulder.hasAttribute("data-mob-hidden");
            shoulder.toggleAttribute("data-mob-hidden", !isHid);
            if (isHid) shoulder.removeAttribute("hidden");
            else shoulder.setAttribute("hidden", "");
          },
        },
        "תמצית צד",
      );
      if (window.innerWidth < 1100) {
        shoulder.setAttribute("hidden", "");
        shoulder.setAttribute("data-mob-hidden", "");
      }
      secEl.appendChild(mobileBtn);
      secEl.appendChild(shoulder);
    }

    col.appendChild(secEl);
  });

  stage.appendChild(col);
}

void initDemoShell("d1", renderCodex);
