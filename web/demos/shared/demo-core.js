/**
 * Shared runtime for D1–D3 architectural demos.
 * Renders real corpus JSON shards using safe DOM APIs (zero innerHTML),
 * Two-Ink tokens, 4-state Verification Seals, and below-span Citation Slips.
 */

export const DEMO_MAAMARIM = [
  { id: "vayeshev-5680-01", label: "פרשת וישב · תר״פ א׳", path: "/data/maamarim/vayeshev/vayeshev-5680-01.json" },
  { id: "vayeshev-5671-01", label: "פרשת וישב · תרע״א א׳", path: "/data/maamarim/vayeshev/vayeshev-5671-01.json" },
];

const NIKUD_RE = /[\u0591-\u05C7]/g;
const HEBREW_LETTERS = "אבגדהוזחטיכלמנסעפצקרשת";

export function el(tag, attrs = null, children = null) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = String(v);
      else if (k.startsWith("on") && typeof v === "function") {
        node.addEventListener(k.slice(2).toLowerCase(), v);
      } else {
        node.setAttribute(k, String(v));
      }
    }
  }
  if (children !== null && children !== undefined) {
    const arr = Array.isArray(children) ? children : [children];
    for (const ch of arr) {
      if (ch === null || ch === undefined || ch === false) continue;
      node.appendChild(typeof ch === "string" ? document.createTextNode(ch) : ch);
    }
  }
  return node;
}

export function svgEl(tag, attrs = null, children = null) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v !== undefined && v !== null) node.setAttribute(k, String(v));
    }
  }
  if (children) {
    const arr = Array.isArray(children) ? children : [children];
    for (const ch of arr) {
      if (ch) node.appendChild(ch);
    }
  }
  return node;
}

export function intToGematria(n) {
  let num = Math.trunc(n);
  if (!Number.isFinite(num) || num <= 0) return "";
  const ones = ["", "א", "ב", "ג", "ד", "ה", "ו", "ז", "ח", "ט"];
  const tens = ["", "י", "כ", "ל", "מ", "נ", "ס", "ע", "פ", "צ"];
  const hundreds = ["", "ק", "ר", "ש", "ת"];
  let out = "";
  while (num >= 400) {
    out += "ת";
    num -= 400;
  }
  if (num >= 100) {
    const h = Math.floor(num / 100);
    out += hundreds[h] || "";
    num %= 100;
  }
  if (num === 15) out += "טו";
  else if (num === 16) out += "טז";
  else {
    out += (tens[Math.floor(num / 10)] || "") + (ones[num % 10] || "");
  }
  return out;
}

export function stripNikud(text) {
  return String(text || "").replace(NIKUD_RE, "");
}

export function getSealStatus(cit) {
  if (!cit) return "unconfirmed";
  if (cit.source_text_available === false || !cit.canonical_excerpt_he) return "unavailable";
  if (cit.verification?.status === "unconfirmed") return "unconfirmed";
  if (cit.verification?.method === "deterministic_ngram") return "deterministic";
  return "blind";
}

export function createSealSvg(status, size = 14) {
  const shapes = [];
  if (status === "deterministic") {
    shapes.push(svgEl("circle", { cx: 7, cy: 7, r: 4.5, fill: "currentColor" }));
  } else if (status === "blind") {
    shapes.push(svgEl("circle", { cx: 7, cy: 7, r: 5, fill: "none", stroke: "currentColor", "stroke-width": 1.5 }));
    shapes.push(svgEl("circle", { cx: 7, cy: 7, r: 2, fill: "currentColor" }));
  } else if (status === "unconfirmed") {
    shapes.push(
      svgEl("circle", {
        cx: 7,
        cy: 7,
        r: 5,
        fill: "none",
        stroke: "currentColor",
        "stroke-width": 1.5,
        "stroke-dasharray": "2.5 2",
      }),
    );
  } else {
    shapes.push(
      svgEl("circle", {
        cx: 7,
        cy: 7,
        r: 5,
        fill: "none",
        stroke: "currentColor",
        "stroke-width": 1.4,
        "stroke-dasharray": "1.6 2",
      }),
    );
  }
  return svgEl(
    "svg",
    {
      width: size,
      height: size,
      viewBox: "0 0 14 14",
      class: `sm-seal sm-seal-${status}`,
      "aria-hidden": "true",
    },
    shapes,
  );
}

export function createCloseIcon(size = 15) {
  return svgEl(
    "svg",
    {
      width: size,
      height: size,
      viewBox: "0 0 20 20",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": 1.5,
      "stroke-linecap": "round",
      class: "sm-icon",
      "aria-hidden": "true",
    },
    [
      svgEl("path", { d: "M5 5l10 10" }),
      svgEl("path", { d: "M15 5L5 15" }),
    ],
  );
}

export function createExternalIcon(size = 14) {
  return svgEl(
    "svg",
    {
      width: size,
      height: size,
      viewBox: "0 0 20 20",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": 1.5,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      class: "sm-icon",
      "aria-hidden": "true",
    },
    [
      svgEl("path", { d: "M11 4h5v5" }),
      svgEl("path", { d: "M16 4l-7.5 7.5" }),
      svgEl("path", { d: "M15 11.5V15a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h3.5" }),
    ],
  );
}

export function buildRawToPointedMap(raw, pointed) {
  const map = new Array(raw.length + 1).fill(0);
  if (!pointed || stripNikud(pointed).length !== stripNikud(raw).length) {
    for (let i = 0; i <= raw.length; i++) map[i] = i;
    return { text: raw, map };
  }
  let pIdx = 0;
  for (let rIdx = 0; rIdx < raw.length; rIdx++) {
    while (pIdx < pointed.length && NIKUD_RE.test(pointed[pIdx])) {
      NIKUD_RE.lastIndex = 0;
      pIdx++;
    }
    NIKUD_RE.lastIndex = 0;
    map[rIdx] = pIdx;
    if (!NIKUD_RE.test(raw[rIdx])) {
      pIdx++;
    }
    NIKUD_RE.lastIndex = 0;
  }
  map[raw.length] = pointed.length;
  return { text: pointed, map };
}

/**
 * Builds an annotated paragraph element from a real corpus Segment,
 * supporting overlapping citations, rashei tevos tooltips, and rubric typos.
 */
export function buildSegmentParagraph(seg, citations, options = {}) {
  const {
    showNikud = true,
    sigilMode = "numeric", // "numeric" | "letter"
    startSigilIndex = 0,
    onCitationClick = null,
    onCitationHover = null,
    activeCitId = null,
  } = options;

  const raw = seg.source_raw || "";
  const usePointed = showNikud && Boolean(seg.source_nikud);
  const { text, map } = usePointed
    ? buildRawToPointedMap(raw, seg.source_nikud)
    : { text: raw, map: Array.from({ length: raw.length + 1 }, (_, i) => i) };

  const segCits = citations.filter((c) => c.seg_index === seg.seg_index && c.source_anchor);
  const markers = [];

  segCits.forEach((cit, idx) => {
    const a = cit.source_anchor;
    if (!a || a.char_end <= a.char_start) return;
    const label =
      sigilMode === "letter"
        ? `(${HEBREW_LETTERS[idx % HEBREW_LETTERS.length] || String(idx + 1)})`
        : `[${String(startSigilIndex + idx + 1)}]`;
    cit._demoSigil = label;
    markers.push({
      kind: "cit",
      start: map[a.char_start] ?? 0,
      end: map[a.char_end] ?? text.length,
      cit,
      sigil: label,
    });
  });

  (seg.rashei_tevos || []).forEach((rt) => {
    if (rt.char_end > rt.char_start) {
      markers.push({
        kind: "rt",
        start: map[rt.char_start] ?? 0,
        end: map[rt.char_end] ?? text.length,
        rt,
      });
    }
  });

  (seg.typos || []).forEach((tp) => {
    if (tp.char_end > tp.char_start) {
      markers.push({
        kind: "typo",
        start: map[tp.char_start] ?? 0,
        end: map[tp.char_end] ?? text.length,
        tp,
      });
    }
  });

  // Sort by start, non-overlapping spans take precedence cleanly
  markers.sort((a, b) => a.start - b.start || (a.kind === "cit" ? -1 : 1));
  const accepted = [];
  let cursor = 0;
  for (const m of markers) {
    if (m.start >= cursor && m.end > m.start) {
      accepted.push(m);
      cursor = m.end;
    }
  }

  const p = el("p", { class: "makor-p", dir: "rtl" });
  let pos = 0;
  for (const m of accepted) {
    if (m.start > pos) {
      p.appendChild(document.createTextNode(text.slice(pos, m.start)));
    }
    const slice = text.slice(m.start, m.end);
    if (m.kind === "cit") {
      const status = getSealStatus(m.cit);
      const isAct = activeCitId === m.cit.citation_id;
      const span = el(
        "span",
        {
          class: `cit-phrase${status === "unconfirmed" ? " is-unconfirmed" : ""}${isAct ? " is-active" : ""}`,
          "data-cit-id": m.cit.citation_id,
          tabindex: "0",
          role: "button",
          "aria-label": m.cit.display_ref_he || m.cit.sefaria_ref || m.cit.citation_id,
        },
        [slice],
      );
      const sigil = el("sup", { class: "cit-siglum", "data-cit-id": m.cit.citation_id }, m.sigil);
      span.appendChild(sigil);

      const activate = (ev) => {
        ev.stopPropagation();
        if (onCitationClick) onCitationClick(span, m.cit);
      };
      span.addEventListener("click", activate);
      span.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activate(ev);
        }
      });
      if (onCitationHover) {
        span.addEventListener("mouseenter", () => onCitationHover(m.cit.citation_id, true));
        span.addEventListener("mouseleave", () => onCitationHover(m.cit.citation_id, false));
      }
      p.appendChild(span);
    } else if (m.kind === "rt") {
      const rtSpan = el(
        "span",
        {
          class: "rt-abbr",
          "data-rt-exp": m.rt.expanded_he,
          title: `ר״ת: ${m.rt.expanded_he}`,
        },
        slice,
      );
      p.appendChild(rtSpan);
    } else if (m.kind === "typo") {
      const tpSpan = el(
        "span",
        {
          class: "text-typo",
          title: `צ״ל: ${m.tp.suggested_nikud || m.tp.suggested_he}`,
        },
        slice,
      );
      p.appendChild(tpSpan);
    }
    pos = m.end;
  }
  if (pos < text.length) {
    p.appendChild(document.createTextNode(text.slice(pos)));
  }
  return p;
}

export function buildHighlightedExcerpt(excerptText, quoteSpans) {
  const wrap = el("div", { class: "demo-slip-excerpt", dir: "rtl" });
  const str = String(excerptText || "");
  if (!str) {
    wrap.textContent = "טקסט המקור אינו זמין במאגר הפתוח.";
    return wrap;
  }
  const spans = Array.isArray(quoteSpans) ? [...quoteSpans].filter((s) => Array.isArray(s) && s[1] > s[0]) : [];
  spans.sort((a, b) => a[0] - b[0]);
  let pos = 0;
  for (const [s, e] of spans) {
    const cs = Math.max(pos, Math.min(str.length, s));
    const ce = Math.max(cs, Math.min(str.length, e));
    if (cs > pos) wrap.appendChild(document.createTextNode(str.slice(pos, cs)));
    if (ce > cs) wrap.appendChild(el("mark", { class: "quote" }, str.slice(cs, ce)));
    pos = ce;
  }
  if (pos < str.length) wrap.appendChild(document.createTextNode(str.slice(pos)));
  return wrap;
}

/**
 * Shared below-span Citation Slip controller for D1, D2, and D3.
 */
export function createSlipController(hostEl, options = {}) {
  const { onHandoffTab = null, onPinBeside = null, onClose = null } = options;
  let currentSlip = null;
  let currentAnchor = null;

  const miniPop = el("div", { class: "demo-mini-pop", hidden: "" });
  document.body.appendChild(miniPop);

  function hideRt() {
    miniPop.setAttribute("hidden", "");
  }

  document.addEventListener("pointerover", (e) => {
    const rt = e.target?.closest?.(".rt-abbr, .text-typo");
    if (!rt) return;
    const msg = rt.getAttribute("title");
    if (!msg) return;
    miniPop.textContent = msg;
    miniPop.removeAttribute("hidden");
    const r = rt.getBoundingClientRect();
    miniPop.style.left = `${Math.round(Math.max(8, Math.min(window.innerWidth - 260, r.left)))}px`;
    miniPop.style.top = `${Math.round(r.bottom + 6)}px`;
  });
  document.addEventListener("pointerout", (e) => {
    if (e.target?.closest?.(".rt-abbr, .text-typo")) hideRt();
  });

  function close() {
    if (currentSlip) {
      currentSlip.remove();
      currentSlip = null;
    }
    if (currentAnchor) {
      currentAnchor.classList.remove("is-active");
      currentAnchor = null;
    }
    if (onClose) onClose();
  }

  function getLastLineRect(node) {
    const rects = node.getClientRects();
    return rects.length > 0 ? rects[rects.length - 1] : node.getBoundingClientRect();
  }

  function open(anchorEl, cit, maamar) {
    if (currentAnchor === anchorEl && currentSlip) {
      close();
      return;
    }
    close();
    currentAnchor = anchorEl;
    anchorEl.classList.add("is-active");

    const status = getSealStatus(cit);
    const refUi = cit.display_ref_he || cit.sefaria_ref || "מקור";
    const extUrl = cit.source_url || cit.sefaria_url || "";

    const actionBtns = [];
    if (extUrl) {
      actionBtns.push(
        el(
          "a",
          {
            class: "demo-slip-icon-btn",
            href: extUrl,
            target: "_blank",
            rel: "noopener noreferrer",
            title: "פתח במקור",
            "aria-label": "פתח במקור",
          },
          [el("span", null, "מקור"), createExternalIcon(14)],
        ),
      );
    }
    if (onPinBeside) {
      actionBtns.push(
        el(
          "button",
          {
            type: "button",
            class: "demo-slip-icon-btn",
            title: "הצמד להשוואה לצד המאמר",
            "aria-label": "הצמד להשוואה",
            onClick: () => onPinBeside(cit),
          },
          ["◫ הצמד"],
        ),
      );
    }
    actionBtns.push(
      el(
        "button",
        {
          type: "button",
          class: "demo-slip-icon-btn",
          title: "סגור",
          "aria-label": "סגור",
          onClick: () => close(),
        },
        [createCloseIcon(14)],
      ),
    );

    const head = el("div", { class: "demo-slip-head" }, [
      el("h3", { class: "demo-slip-title", dir: "rtl" }, [
        createSealSvg(status, 14),
        el("span", null, refUi),
      ]),
      el("div", { class: "demo-slip-actions" }, actionBtns),
    ]);

    const scroll = el("div", { class: "demo-slip-scroll" });
    const l1 = el("div", { class: "demo-slip-l1" }, [
      buildHighlightedExcerpt(cit.canonical_excerpt_he, cit.quote_spans),
    ]);
    scroll.appendChild(l1);

    const l2Container = el("div", { class: "demo-slip-l2", hidden: "" });

    const tabs = [];
    if ((cit.expounding_sources || []).length > 0) {
      tabs.push({ id: "expounders", label: `מפרשים (${cit.expounding_sources.length})` });
    }
    const segParallels = (maamar?.parallels || []).filter((p) => p.seg_index === cit.seg_index);
    if (segParallels.length > 0) {
      tabs.push({ id: "parallels", label: `מקבילות (${segParallels.length})` });
    }
    tabs.push({ id: "verify", label: "אימות" });

    let activeTab = null;
    const footer = el("div", { class: "demo-slip-footer", role: "tablist" });
    scroll.appendChild(footer);
    scroll.appendChild(l2Container);

    const renderL2 = (tabId) => {
      l2Container.textContent = "";
      l2Container.removeAttribute("hidden");
      if (tabId === "expounders") {
        (cit.expounding_sources || []).forEach((exp) => {
          l2Container.appendChild(
            el("div", { class: "demo-slip-row" }, [
              el("strong", { dir: "rtl" }, exp.display_he),
              exp.one_line_note_he ? el("div", { dir: "rtl" }, exp.one_line_note_he) : null,
            ]),
          );
        });
      } else if (tabId === "parallels") {
        segParallels.forEach((p) => {
          l2Container.appendChild(
            el("div", { class: "demo-slip-row" }, [
              el("strong", { dir: "rtl" }, p.display_ref_he || p.sefaria_ref || p.target_work?.sefer_he || ""),
              p.one_line_note_he ? el("div", { dir: "rtl" }, p.one_line_note_he) : null,
            ]),
          );
        });
      } else if (tabId === "verify") {
        const statusText =
          status === "deterministic"
            ? "אומת בהשוואה מילולית אוטומטית"
            : status === "blind"
              ? "אומת ע״י משגיח עיוור חסר-הקשר"
              : status === "unavailable"
                ? "טקסט המקור המלא אינו זמין דיגיטלית"
                : "מראה מקום ממתין לאימות משלים";
        l2Container.appendChild(
          el("div", { class: "demo-slip-row", style: "display:flex;align-items:center;gap:6px;" }, [
            createSealSvg(status, 13),
            el("span", null, statusText),
          ]),
        );
        if (cit.source_anchor?.exact_text) {
          l2Container.appendChild(
            el("div", { class: "demo-slip-row" }, [
              el("span", { style: "color:var(--ink-3);" }, "בש״מ: "),
              el("span", { dir: "rtl" }, cit.source_anchor.exact_text),
            ]),
          );
        }
        if (cit.diyuk_check?.has_verbal_diyuk && cit.diyuk_check.diyuk_phrase_he) {
          l2Container.appendChild(
            el("div", { class: "demo-slip-row" }, `דיוק מילולי: ”${cit.diyuk_check.diyuk_phrase_he}“`),
          );
        }
      }
    };

    tabs.forEach((t) => {
      const btn = el(
        "button",
        {
          type: "button",
          role: "tab",
          class: "demo-slip-tab",
          "aria-selected": "false",
          onClick: () => {
            if (onHandoffTab) {
              onHandoffTab(t.id, cit, segParallels);
              return;
            }
            const next = activeTab === t.id ? null : t.id;
            activeTab = next;
            footer.querySelectorAll(".demo-slip-tab").forEach((b) => {
              const sel = b === btn && next !== null;
              b.classList.toggle("active", sel);
              b.setAttribute("aria-selected", sel ? "true" : "false");
            });
            if (next === null) {
              l2Container.setAttribute("hidden", "");
              l2Container.textContent = "";
            } else {
              renderL2(next);
            }
          },
        },
        t.label,
      );
      footer.appendChild(btn);
    });

    const slip = el(
      "div",
      {
        class: "demo-slip",
        role: "dialog",
        "aria-label": refUi,
        onClick: (e) => e.stopPropagation(),
      },
      [head, scroll],
    );
    hostEl.appendChild(slip);
    currentSlip = slip;

    // Position strictly below origin span last line (or flip above near viewport bottom)
    if (window.innerWidth >= 720) {
      const hostRect = hostEl.getBoundingClientRect();
      const spanRect = getLastLineRect(anchorEl);
      const slipW = Math.min(544, Math.max(260, hostRect.width - 32));
      const slipH = slip.offsetHeight || 220;
      const spaceBelow = window.innerHeight - spanRect.bottom;
      const spaceAbove = spanRect.top - 56;
      const placeAbove = spaceBelow < Math.min(slipH + 24, 240) && spaceAbove > spaceBelow;
      const rawLeft = spanRect.left + spanRect.width / 2 - slipW / 2 - hostRect.left;
      const left = Math.round(Math.max(12, Math.min(hostRect.width - slipW - 12, rawLeft)));
      const top = Math.round(
        placeAbove
          ? spanRect.top - hostRect.top - slipH - 10
          : spanRect.bottom - hostRect.top + 8,
      );
      const tickX = Math.round(
        Math.max(20, Math.min(slipW - 20, spanRect.left + spanRect.width / 2 - (hostRect.left + left))),
      );
      slip.style.width = `${slipW}px`;
      slip.style.left = `${left}px`;
      slip.style.top = `${top}px`;
      slip.style.setProperty("--tick-x", `${tickX}px`);
      slip.classList.toggle("placed-above", placeAbove);
    }
  }

  document.addEventListener("click", (e) => {
    if (!currentSlip) return;
    if (!e.target?.closest?.(".demo-slip, .cit-phrase, .cit-siglum, [data-cit-id]")) {
      close();
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
  });

  return { open, close };
}

export async function initDemoShell(activeRoute, onRender) {
  const params = new URLSearchParams(window.location.search);
  let maamarId = params.get("maamar") || DEMO_MAAMARIM[0].id;
  if (!DEMO_MAAMARIM.some((m) => m.id === maamarId)) maamarId = DEMO_MAAMARIM[0].id;

  let theme = localStorage.getItem("sm_demo_theme") || "light";
  let showNikud = localStorage.getItem("sm_demo_nikud") !== "0";
  const applyTheme = (t) => {
    theme = t;
    localStorage.setItem("sm_demo_theme", t);
    if (t === "light") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = t;
  };
  applyTheme(theme);

  const cache = new Map();
  async function loadMaamar(id) {
    if (cache.has(id)) return cache.get(id);
    const meta = DEMO_MAAMARIM.find((m) => m.id === id) || DEMO_MAAMARIM[0];
    const resp = await fetch(meta.path);
    if (!resp.ok) throw new Error(`HTTP ${resp.status} loading ${meta.path}`);
    const data = await resp.json();
    cache.set(id, data);
    return data;
  }

  const navItems = [
    { key: "app", label: "Phase 1 App", href: "/" },
    { key: "gallery", label: "גלריה", href: "/web/demos/index.html" },
    { key: "d1", label: "D1 · Quiet Codex", href: "/web/demos/designs/d1-quiet-codex.html" },
    { key: "d2", label: "D2 · צורת הדף", href: "/web/demos/designs/d2-tzuras-hadaf.html" },
    { key: "d3", label: "D3 · Study Desk", href: "/web/demos/designs/d3-study-desk.html" },
  ];

  const topbarHost = document.getElementById("demo-topbar");
  const themeBtns = new Map();
  let nikudBtn = null;

  const rerender = async () => {
    themeBtns.forEach((btn, k) => btn.classList.toggle("active", k === theme));
    if (nikudBtn) {
      nikudBtn.classList.toggle("active", showNikud);
      nikudBtn.setAttribute("aria-pressed", String(showNikud));
    }
    const maamar = await loadMaamar(maamarId);
    onRender(maamar, { showNikud, theme, maamarId });
  };

  if (topbarHost) {
    const select = el(
      "select",
      {
        class: "demo-select",
        "aria-label": "בחר מאמר",
        onChange: (e) => {
          maamarId = e.target.value;
          void rerender();
        },
      },
      DEMO_MAAMARIM.map((m) =>
        el("option", { value: m.id, ...(m.id === maamarId ? { selected: "" } : {}) }, m.label),
      ),
    );

    const themeGroup = el(
      "div",
      { class: "demo-seg-group", role: "group", "aria-label": "ערכת צבעים" },
      [
        ["light", "קלף"],
        ["sepia", "ספיה"],
        ["dark", "כהה"],
      ].map(([key, label]) => {
        const b = el(
          "button",
          {
            type: "button",
            class: `demo-btn${theme === key ? " active" : ""}`,
            onClick: () => {
              applyTheme(key);
              themeBtns.forEach((btn, k) => btn.classList.toggle("active", k === theme));
            },
          },
          label,
        );
        themeBtns.set(key, b);
        return b;
      }),
    );

    nikudBtn = el(
      "button",
      {
        type: "button",
        class: `demo-btn${showNikud ? " active" : ""}`,
        "aria-pressed": String(showNikud),
        onClick: () => {
          showNikud = !showNikud;
          localStorage.setItem("sm_demo_nikud", showNikud ? "1" : "0");
          void rerender();
        },
      },
      "ניקוד",
    );

    topbarHost.appendChild(
      el("div", { class: "demo-topbar-inner" }, [
        el("a", { class: "demo-brand", href: "/web/demos/index.html" }, [
          el("span", { class: "demo-brand-seal" }, "ש״מ"),
          el("span", null, "שם משמואל · מתווה עיצוב"),
        ]),
        el(
          "nav",
          { class: "demo-nav", "aria-label": "ניווט דגמים" },
          navItems.map((it) =>
            el(
              "a",
              {
                class: `demo-nav-link${activeRoute === it.key ? " active" : ""}`,
                href: it.href,
              },
              it.label,
            ),
          ),
        ),
        el("div", { class: "demo-controls" }, [
          ...(activeRoute === "gallery" ? [] : [select, el("div", { class: "demo-seg-group" }, [nikudBtn])]),
          themeGroup,
        ]),
      ]),
    );
  }

  if (activeRoute !== "gallery") {
    await rerender();
  } else {
    themeBtns.forEach((btn, k) => btn.classList.toggle("active", k === theme));
  }
}
