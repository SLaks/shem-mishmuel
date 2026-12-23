import type {
  DemoCitation,
  DemoMaamar,
  DemoParallel,
  DemoRenderState,
  SlipTabId,
} from "../shared/demo-core.ts";
import {
  buildHighlightedExcerpt,
  buildSegmentParagraph,
  createCloseIcon,
  createSealSvg,
  createSlipController,
  el,
  getSealStatus,
  initDemoShell,
  intToGematria,
} from "../shared/demo-core.ts";

const railNode = document.getElementById("d3-rail");
const centerNode = document.getElementById("d3-center");
const ledgerNode = document.getElementById("d3-ledger");
if (!railNode || !centerNode || !ledgerNode) {
  throw new Error("Missing D3 mount elements");
}
const railEl: HTMLElement = railNode;
const centerEl: HTMLElement = centerNode;
const ledgerEl: HTMLElement = ledgerNode;

interface HandoffState {
  readonly tabId: SlipTabId;
  readonly cit: DemoCitation;
  readonly segParallels: readonly DemoParallel[];
}

let currentMaamar: DemoMaamar | null = null;
let activeSegIdx = 1;
let pinnedCit: DemoCitation | null = null;
let handoffState: HandoffState | null = null;
let observer: IntersectionObserver | null = null;

function renderLedger(): void {
  ledgerEl.textContent = "";
  if (!currentMaamar) return;
  const maamar = currentMaamar;

  const pinSlot = el("div", {
    class: "d3-pin-slot",
    id: "d3-pin-slot",
    ...(pinnedCit ? {} : { hidden: "" }),
  });
  if (pinnedCit) {
    const refUi = pinnedCit.display_ref_he || pinnedCit.sefaria_ref || "";
    pinSlot.appendChild(
      el("div", { class: "d3-pin-head" }, [
        el("span", { class: "d3-pin-ref", dir: "rtl" }, [
          createSealSvg(getSealStatus(pinnedCit), 13),
          el("span", null, refUi),
        ]),
        el(
          "button",
          {
            type: "button",
            class: "demo-slip-icon-btn",
            "aria-label": "בטל הצמדה",
            onClick: () => {
              pinnedCit = null;
              renderLedger();
            },
          },
          [createCloseIcon(13)],
        ),
      ]),
    );
    pinSlot.appendChild(
      buildHighlightedExcerpt(pinnedCit.canonical_excerpt_he, pinnedCit.quote_spans),
    );
  }
  ledgerEl.appendChild(pinSlot);

  if (handoffState) {
    const { tabId, cit, segParallels } = handoffState;
    const handoffBlock = el("div", { class: "d3-ledger-block", id: "d3-handoff-panel" }, [
      el("div", { class: "d3-ledger-title" }, [
        el("span", null, `פירוט מתוך המובאה: ${cit.display_ref_he || cit.sefaria_ref || ""}`),
        el(
          "button",
          {
            type: "button",
            class: "demo-slip-icon-btn",
            "aria-label": "סגור פירוט",
            onClick: () => {
              handoffState = null;
              renderLedger();
            },
          },
          [createCloseIcon(13)],
        ),
      ]),
    ]);
    if (tabId === "expounders") {
      (cit.expounding_sources ?? []).forEach((exp) => {
        handoffBlock.appendChild(
          el("div", { class: "demo-slip-row" }, [
            el("strong", { dir: "rtl" }, exp.display_he),
            exp.one_line_note_he ? el("div", { dir: "rtl" }, exp.one_line_note_he) : null,
          ]),
        );
      });
    } else if (tabId === "parallels") {
      segParallels.forEach((p) => {
        handoffBlock.appendChild(
          el("div", { class: "demo-slip-row" }, [
            el(
              "strong",
              { dir: "rtl" },
              p.display_ref_he || p.sefaria_ref || p.target_work?.sefer_he || "",
            ),
            p.one_line_note_he ? el("div", { dir: "rtl" }, p.one_line_note_he) : null,
          ]),
        );
      });
    } else {
      const status = getSealStatus(cit);
      handoffBlock.appendChild(
        el("div", { class: "demo-slip-row", style: "display:flex;align-items:center;gap:6px;" }, [
          createSealSvg(status, 13),
          el(
            "span",
            null,
            status === "deterministic"
              ? "אומת בהשוואה מילולית אוטומטית"
              : status === "blind"
                ? "אומת ע״י משגיח עיוור חסר-הקשר"
                : status === "unavailable"
                  ? "טקסט המקור המלא אינו זמין דיגיטלית"
                  : "מראה מקום ממתין לאימות משלים",
          ),
        ]),
      );
      if ((cit.diyuk_check?.has_verbal_diyuk ?? false) && cit.diyuk_check?.diyuk_phrase_he) {
        handoffBlock.appendChild(
          el("div", { class: "demo-slip-row" }, `דיוק מילולי: ”${cit.diyuk_check.diyuk_phrase_he}“`),
        );
      }
    }
    ledgerEl.appendChild(handoffBlock);
  }

  const seg = (maamar.segments ?? []).find((s) => s.seg_index === activeSegIdx);
  const gem = intToGematria(activeSegIdx);
  ledgerEl.appendChild(
    el("div", { class: "d3-ledger-block" }, [
      el("div", { class: "d3-ledger-title" }, [el("span", null, `ביאור מהלך · אות ${gem}`)]),
      el(
        "div",
        {
          style: "font-family:var(--font-biur);font-size:1rem;line-height:1.6;color:var(--ink-2);",
          dir: "rtl",
        },
        seg?.step_he || maamar.mavo?.summary_he || "",
      ),
    ]),
  );

  const segCits = (maamar.citations ?? []).filter((c) => c.seg_index === activeSegIdx);
  const citsBlock = el("div", { class: "d3-ledger-block" }, [
    el("div", { class: "d3-ledger-title" }, [
      el("span", null, `מראי מקומות באות ${gem} (${String(segCits.length)})`),
    ]),
  ]);
  if (segCits.length === 0) {
    citsBlock.appendChild(
      el(
        "div",
        { style: "font-size:var(--fs-micro);color:var(--ink-3);" },
        "אין ציטוטים מסומנים בפסקה זו.",
      ),
    );
  } else {
    const list = el("div", { class: "d3-ledger-list" });
    segCits.forEach((cit) => {
      const refUi = cit.display_ref_he || cit.sefaria_ref || "";
      list.appendChild(
        el(
          "button",
          {
            type: "button",
            class: "d3-cit-row",
            onClick: () => {
              const anchor = centerEl.querySelector<HTMLElement>(
                `.cit-phrase[data-cit-id="${cit.citation_id}"]`,
              );
              if (anchor) slipCtrl.open(anchor, cit, maamar);
            },
          },
          [el("span", { dir: "rtl" }, refUi), createSealSvg(getSealStatus(cit), 12)],
        ),
      );
    });
    citsBlock.appendChild(list);
  }
  ledgerEl.appendChild(citsBlock);

  const segPars = (maamar.parallels ?? []).filter((p) => p.seg_index === activeSegIdx);
  if (segPars.length > 0) {
    const parsBlock = el("div", { class: "d3-ledger-block" }, [
      el("div", { class: "d3-ledger-title" }, [
        el("span", null, `עיונים והשוואות (${String(segPars.length)})`),
      ]),
    ]);
    segPars.forEach((p) => {
      parsBlock.appendChild(
        el("div", { class: "demo-slip-row" }, [
          el(
            "strong",
            { dir: "rtl", style: "font-size:var(--fs-micro);" },
            p.display_ref_he || p.target_work?.sefer_he || "",
          ),
          p.one_line_note_he
            ? el(
                "div",
                { dir: "rtl", style: "font-size:var(--fs-micro);color:var(--ink-2);" },
                p.one_line_note_he,
              )
            : null,
        ]),
      );
    });
    ledgerEl.appendChild(parsBlock);
  }
}

const slipCtrl = createSlipController(centerEl, {
  onHandoffTab: (tabId, cit, segParallels) => {
    handoffState = { tabId, cit, segParallels };
    renderLedger();
  },
  onPinBeside: (cit) => {
    pinnedCit = cit;
    renderLedger();
  },
});

function updateActiveSeg(segIdx: number): void {
  if (activeSegIdx === segIdx) return;
  activeSegIdx = segIdx;
  railEl.querySelectorAll<HTMLElement>(".d3-outline-btn").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset["seg"]) === segIdx);
  });
  renderLedger();
}

function renderDesk(maamar: DemoMaamar, { showNikud }: DemoRenderState): void {
  currentMaamar = maamar;
  pinnedCit = null;
  handoffState = null;
  slipCtrl.close();
  if (observer) {
    observer.disconnect();
    observer = null;
  }
  railEl.textContent = "";
  centerEl.textContent = "";

  const bodySegs = (maamar.segments ?? []).filter(
    (s) => !(s.discourse_role === "year_header" && (s.source_raw || "").length < 40),
  );
  activeSegIdx = bodySegs[0]?.seg_index ?? 1;

  railEl.appendChild(el("div", { class: "d3-rail-heading" }, "מבנה המאמר"));
  bodySegs.forEach((seg) => {
    const gem = intToGematria(seg.seg_index);
    railEl.appendChild(
      el(
        "button",
        {
          type: "button",
          class: `d3-outline-btn${seg.seg_index === activeSegIdx ? " active" : ""}`,
          "data-seg": seg.seg_index,
          onClick: () => {
            updateActiveSeg(seg.seg_index);
            centerEl
              .querySelector(`[data-seg="${String(seg.seg_index)}"]`)
              ?.scrollIntoView({ behavior: "smooth", block: "start" });
          },
        },
        [
          el("span", null, `אות ${gem}`),
          el("span", { style: "color:var(--ink-4);" }, seg.discourse_role || ""),
        ],
      ),
    );
  });

  const inner = el("article", { class: "d3-center-inner" });
  inner.appendChild(
    el("div", { class: "d3-meta-bar" }, `${maamar.section_title_he || ""} · ${maamar.year_he || ""}`),
  );
  inner.appendChild(el("h1", { class: "d3-title", dir: "rtl" }, maamar.title?.header_he || ""));
  if (maamar.title?.dibur_hamatchil_he) {
    inner.appendChild(
      el("p", { class: "d3-dh", dir: "rtl" }, `ד״ה ${maamar.title.dibur_hamatchil_he}`),
    );
  }

  if (maamar.mavo) {
    const tbody = el("tbody");
    if (maamar.mavo.summary_he) {
      tbody.appendChild(
        el("tr", null, [el("th", null, "מהלך"), el("td", { dir: "rtl" }, maamar.mavo.summary_he)]),
      );
    }
    if (maamar.mavo.core_yesod?.statement_he) {
      tbody.appendChild(
        el("tr", null, [
          el("th", null, "יסוד"),
          el("td", { dir: "rtl" }, maamar.mavo.core_yesod.statement_he),
        ]),
      );
    }
    const firstKushya = maamar.mavo.kushyos?.[0]?.question_he;
    if (firstKushya) {
      tbody.appendChild(
        el("tr", null, [el("th", null, "קושיא מרכזית"), el("td", { dir: "rtl" }, firstKushya)]),
      );
    }
    inner.appendChild(el("table", { class: "d3-mavo-table", "aria-label": "טבלת מבוא" }, [tbody]));
  }

  const allCits = maamar.citations ?? [];
  let citCursor = 0;
  const segNodes: HTMLElement[] = [];

  bodySegs.forEach((seg) => {
    const segCitsCount = allCits.filter((c) => c.seg_index === seg.seg_index).length;
    const sEl = el(
      "section",
      {
        class: "d3-seg",
        "data-seg": seg.seg_index,
        "aria-label": `אות ${intToGematria(seg.seg_index)}`,
      },
      [
        el("div", { class: "d3-seg-head" }, [
          el("span", { class: "d3-seg-num" }, `אות ${intToGematria(seg.seg_index)}`),
          el("span", null, seg.discourse_role || ""),
        ]),
        buildSegmentParagraph(seg, allCits, {
          showNikud,
          sigilMode: "numeric",
          startSigilIndex: citCursor,
          onCitationClick: (anchorEl, cit) => {
            updateActiveSeg(seg.seg_index);
            slipCtrl.open(anchorEl, cit, maamar);
          },
        }),
      ],
    );
    citCursor += segCitsCount;
    inner.appendChild(sEl);
    segNodes.push(sEl);
  });

  centerEl.appendChild(inner);
  renderLedger();

  if (typeof IntersectionObserver !== "undefined") {
    observer = new IntersectionObserver(
      (entries) => {
        const vis = entries.find((e) => e.isIntersecting);
        if (vis) updateActiveSeg(Number(vis.target.getAttribute("data-seg")));
      },
      { rootMargin: "-20% 0px -65% 0px", threshold: 0.01 },
    );
    const obs = observer;
    segNodes.forEach((n) => {
      obs.observe(n);
    });
  }
}

void initDemoShell("d3", renderDesk);
