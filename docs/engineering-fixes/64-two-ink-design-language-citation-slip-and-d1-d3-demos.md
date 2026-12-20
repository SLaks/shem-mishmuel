# 64 — Two-Ink Design Language, Below-Span Citation Slip & D1–D3 Layout Prototypes

## Summary

- Replaces rainbow stream badges, emoji-prefixed UI buttons, decorative double borders, and an intrusive full-height citation drawer with a cohesive **Two-Ink Sefer Craft** design system across the React reading application ([web/styles.css](../../web/styles.css), [index.html](../../index.html), [Icons.tsx](../../web/src/components/common/Icons.tsx), [DisplayPrefsPopover.tsx](../../web/src/components/common/DisplayPrefsPopover.tsx)).
- Reorganizes citation, parallel, and internal self-reference popups into an anchored **below-span Citation Slip** ([CitationSlip.tsx](../../web/src/components/reader/CitationSlip.tsx), [CitationSlip.module.css](../../web/src/components/reader/CitationSlip.module.css)) whose Layer 1 presents strictly the source reference, 4-state Verification Seal, external source link, and source excerpt directly below the clicked *Shem MiShmuel* span, progressively disclosing witnesses, expounders, parallels, cross-references, unavailable search leads, and verification receipts in Layer-2 underline tabs (and reserving `#source-drawer` for the dockable Blind Audit viewer).
- Builds three interactive layout prototypes (`D1: Quiet Codex`, `D2: Tzuras HaDaf`, `D3: Study Desk`) plus a shared design-system gallery under `web/demos/` ([web/demos/index.html](../../web/demos/index.html)) powered by real corpus JSON shards and safe DOM construction ([demo-core.js](../../web/demos/shared/demo-core.js)).

---

## Details

### 1. Unified Two-Ink Design Language & Nikud-Safe Inline Grammar

1. **Three High-Contrast Paper Surfaces, Tactile Button System & Two Functional Inks** ([web/styles.css](../../web/styles.css), [index.html](../../index.html)):
   - Defines explicit high-contrast tonal surfaces (`--paper-0`, `--paper-1`, `--paper-2`), four ink levels (`--ink-1`..`--ink-4`, all `>= 6.1:1` across Linen, Sepia, and Ink), hairline rules (`--rule-1`, `--rule-2`), and semantic inks: Prussian Slate (`--slate`) for cited/parallel links and Rubric Oxblood (`--rubric`) exclusively for diplomatic typo notes, alongside forest Seal Green (`--seal`) for verification status.
   - Paper presets are calibrated for Linen (`#F7F4EE`, default, `--ink-1: #141210`, `--slate: #153159`, `--rubric: #851F0D`), Sepia (`#F1E7D4`, `--ink-1: #1F170F`, `--slate: #18365C`, `--rubric: #7F210E`), and Ink (`#141312`, `--ink-1: #F4EFE6`, `--slate: #AAC6EE`, `--rubric: #F09C84`), with `Frank Ruhl Libre` defaulted for Makor text.
   - Defines shared tactile button tokens (`--btn-bg`, `--btn-bg-hover`, `--btn-border`, `--btn-border-hover`, `--btn-ink`, `--btn-shadow`, `--btn-primary-bg`, `--btn-primary-ink`, `--btn-seal-bg`, `--btn-seal-ink`) applied uniformly across `.main-tab`, `.icon-btn`, `.trust-pill`, `.mobile-bar-btn`, `.lang-btn`, `.axis-tab`, `.study-mode-btn`, `.subtle-btn`, `.subtab-btn`, `.pill-filter`, `.iyun-filter-btn`, `.mini-pill`, `.learned-toggle-btn`, `.seg-tool-btn` (resting opacity raised to `0.85`), `.mavo-anchor-btn`, `.locus-chip`, `.return-trail-btn`, `.seg-highlight-del`, `.prefs-opt-btn`, `.mistake-cat-pill`, `.kinyan-reveal-btn`, and `.rtPopoverReportBtn` so no interactive button appears as loose unbordered text.
   - Retires all 10 `--stream-*` rainbow pill colors and decorative double card borders (`.sefer-sheet::before` removed).
2. **Unified 1.5px Monoline Iconography & 4-State Verification Seal** ([Icons.tsx](../../web/src/components/common/Icons.tsx), [sealStatus.ts](../../web/src/utils/sealStatus.ts)):
   - Replaces Unicode dingbats and emoji prefixes (`🖨`, `✓`, `⤢`, `↩`, `📋`, `🖍`, `📝`, `🔖`, `⬇`, `⬆`, `📥`, `🚩`, `🗑`, `○`) across TopBar, ToC, segment gutter tools, selection toolbar, study controls, print modal, and mistake modal with crisp `20x20` (`stroke-width: 1.5`) monoline SVG icons.
   - Introduces the `14x14` `VerificationSeal` with four distinct geometric states (`deterministic` filled disc, `blind` concentric seal, `unconfirmed` dashed circle, `unavailable` muted dotted ring) and clean `sealStatus.ts` helpers separated from React component files for Fast Refresh compatibility.
3. **Decluttered TopBar, Display Preferences & Cardless Concordances** ([TopBar.tsx](../../web/src/components/layout/TopBar.tsx), [DisplayPrefsPopover.tsx](../../web/src/components/common/DisplayPrefsPopover.tsx)):
   - Trims desktop TopBar to four underline-indicated section links plus five monoline utility controls (`Search`, `My Study`, `Mistakes`, `Display Prefs`, and the `VerificationSeal` provenance badge), consolidating Theme, Font Family, Font Scale (`%`), Nikud/Punctuation toggles, Density, Language (`עב | EN`), and inline annotation checkboxes inside `#display-prefs-popover`.
   - Flattens ToC navigation and index views (`.index-card`, `.theme-constellation-card`, `.locus-chip`) onto hairline rules (`32px` breathing rhythm between segments; `.seg-gutter-tools` revealed on hover/focus/active).
4. **Nikud-Safe Inline Grammar** ([web/styles.css](../../web/styles.css), [SeferReader.tsx](../../web/src/components/reader/SeferReader.tsx)):
   - Replaces resting underlines on `.cit-phrase`, `.rt-abbr`, and `.term-gloss` (which previously crossed Hebrew sub-linear vowel points) with quiet Slate ink shift (`--slate`) on citations and hover/focus-only dotted underlines offset to `0.52em`.
   - Marks diplomatic Piotrków print typos via a superscript rubric degree glyph (`.text-typo::after` `"°"`), suppressed cleanly when `data-quiet-markup="true"` is enabled.
   - Orders inline annotation trigger matching (`.rt-abbr, .term-gloss, .text-typo`) ahead of `.cit-phrase` inside `SeferReader` `handleClick` so nested glosses/abbreviations inside cited phrases open `#rt-popover` rather than opening the citation slip.

### 2. Below-Span Citation Slip (`CitationSlip.tsx`)

1. **Viewport-Anchored Layer-1 Purity** ([CitationSlip.tsx](../../web/src/components/reader/CitationSlip.tsx), [popoverStore.ts](../../web/src/reader/popoverStore.ts)):
   - Uses `getClientRects()` (`getLastLineAnchorRect`) so `#citation-slip` (`<= 544px` wide) anchors directly below the last line of the clicked origin span (flipping above only when bottom clearance is insufficient) with its notched pointer aligned horizontally to the span.
   - On desktop, when an open or expanded slip extends below the viewport (`computeSlipScrollDelta` in [slipHelpers.ts](../../web/src/reader/slipHelpers.ts)), smoothly scrolls down (respecting `prefers-reduced-motion`) just enough to bring both the entire popup and the entire `.cit-active` highlighted source span into view without clipping the top behind `.top-bar`.
   - On desktop, exposes a corner resize handle (`data-slip-resize="1"`, `:dir(rtl)`-aware cursor/flip, arrow-key support, double-click/Enter reset) clamped via `clampSlipSize()` in [slipHelpers.ts](../../web/src/reader/slipHelpers.ts) and persisted to `localStorage` (`sm_citation_slip_size_v1`). On opening a new popup, `resolveSlipCardHeightStyle()` applies only `maxHeight` (fit-to-content) so shorter popups shrink to fit without overwriting the stored taller height; expanding or collapsing content animates the card height back toward the stored limit via the Web Animations API (respecting `prefers-reduced-motion`).
   - Layer 1 displays strictly the source reference header (with `VerificationSeal`, toggleable `aria-pressed` header buttons for Diyuk diff, Study Desk pin, and inline pop-in pin using `.headerBtnActive` primary fills, a single labeled external source button such as `ספריא`, and a bordered Close button) and the high-contrast (`--ink-1`) source excerpt (`HighlightedExcerpt` with `quote_spans` + `diyuk_span`) plus a bordered `המשך`/`פחות` expand button when truncated.
   - When multiple citations overlap the same phrase, renders a dedicated tinted `.overlapBar` strip below the header with labeled `הקודם`/`הבא` buttons and counter (`מובאה X מתוך Y במילים אלו`).
   - Separates maamar-level citation stepping into a dedicated bottom `.navFooter` strip with labeled `הקודם`/`הבא` buttons and position readout (`מובאה X מתוך Y`).
   - On viewports under `720px`, renders as a touch swipe-down bottom sheet (`attachBottomSheetSwipe` bound to `[data-slip-header="1"]`).
2. **Progressive Layer-2 Disclosure Tabs**:
   - Places tactile, bordered WAI-ARIA `role="tablist"` buttons (`עדים`, `מפרשים`, `מקבילות`, `בשם משמואל`, `חיפוש`, `אימות`, `ביאור`, `הקשר ואימות`) directly **above** the expanding Layer-2 `role="tabpanel"` so content always opens immediately beneath the clicked button.
   - Keeps the tactile **Report mistake** button (`data-report-drawer="citation|parallel|selfref"`, gated on `isTopCard`) always visible at the inline-end of `.tabBar` outside `role="tablist"` across citation, parallel, and self-reference slips so users never have to open the Verification or Context tab first to report an error.
   - Preserves `#source-drawer` exclusively for full Blind Audit reports (`?audit=...`) including side-by-side desktop docking (`#btn-drawer-dock`).
3. **Citation Slip Refinements (EN Chevron Directionality, Full-Span Highlight, Stacked Nested Slips & In Sefer Snippets)**:
   - Switches `.icon-directional` in [web/styles.css](../../web/styles.css) from `[dir="rtl"] .icon-directional` to `.icon-directional:dir(rtl)` so `Prev`/`Next` chevrons inside English `dir="ltr"` containers are never mirrored by the root `html[dir="rtl"]` attribute.
   - Highlights every sibling `.cit-phrase` slice matching `data-cit-ids` (plus `.cit-sup`, `.self-ref-link`, and `.ayen-od-link`) via `highlightFullSourceSpan()` in [CitationSlip.tsx](../../web/src/components/reader/CitationSlip.tsx) so spans split by nested abbreviations, glosses, typos, punctuation edits, or overlapping citations stay wholly highlighted while open.
   - Supports stacked nested footnotes (`ChainChips`, header `chainCrumb`, and `Parallels` tab links) with the newest slip rendered above previous context slips (`#citation-slip` stack wrapper, per-card tab state preservation, `popNestedSlipIfAny()` on `Escape` and top close button, max `4` context layers, loop deduplication).
   - Adds lazy, word-boundary-snapped expandable snippets (`<details>`) to every `In Sefer` row via [InSeferSnippetRow.tsx](../../web/src/components/reader/InSeferSnippetRow.tsx) and pure maqaf-safe [slipHelpers.ts](../../web/src/reader/slipHelpers.ts) (`extractRelevantSnippet`), highlighting the matched anchor in the target maamar with nikud support (`tests/js/slip-helpers.test.ts`).

### 3. Interactive D1–D3 Layout Prototypes (`web/demos/`)

1. **Shared Corpus & Slip Runtime** ([demo-core.js](../../web/demos/shared/demo-core.js), [tokens.css](../../web/demos/shared/tokens.css)):
   - Fetches real corpus JSON shards (`/data/maamarim/vayeshev/vayeshev-5680-01.json` and `vayeshev-5671-01.json`) via safe DOM helpers (`createElement` / `textContent`, zero `innerHTML`) with shared Linen/Sepia/Ink theme persistence, Nikud toggle, raw-to-pointed span mapping, and a shared below-span Citation Slip controller.
   - Serves Vite dev assets via external `.js` entry modules (`web/demos/index.js`, `d1-quiet-codex.js`, `d2-tzuras-hadaf.js`, `d3-study-desk.js`) to avoid `@vitejs/plugin-react` `?html-proxy` script-transform failures on auxiliary HTML pages, and uses local `/fonts/SBL_Hbrw.ttf` plus system font stacks for zero offline console errors.
2. **Three Distinct Typographic Directions**:
   - **D1 — Quiet Codex** ([d1-quiet-codex.html](../../web/demos/designs/d1-quiet-codex.html)): sheetless `--paper-0` surface, centered `32em` reading column, hairline prologue + `❧` fleuron, and `11em` outer shoulder-note *biur* above `1100px`.
   - **D2 — Tzuras HaDaf** ([d2-tzuras-hadaf.html](../../web/demos/designs/d2-tzuras-hadaf.html)): 3-zone classical Daf (`13em | 30em | 13em`) divided by `1px` rules with per-segment `(א)(ב)(ג)` Hebrew sigla and dynamic `positionEinMishpat()` vertical alignment with collision-free stacking and bidirectional hover highlighting.
   - **D3 — Study Desk** ([d3-study-desk.html](../../web/demos/designs/d3-study-desk.html)): 3-column architectural workbench (`220px` structure rail, `33em` ragged-RTL Makor + 2-column Mavo reference table, `360px` `IntersectionObserver`-synced Chavruta ledger) featuring right-pane Layer-2 tab handoff and a `[◫]` pin-beside comparison slot.

### 4. Verification

- TypeScript + ESLint + JS Unit Tests (`npm run check`): passed cleanly (`tsc`, `eslint --max-warnings=0`, 171/171 unit tests).
- Vite Production Build (`npm run build`): passed cleanly (`dist/` bundle generated).
- Demo Playwright Probe (`verify-demos.mjs`): verified `/web/demos/index.html`, `d1-quiet-codex.html`, `d2-tzuras-hadaf.html`, and `d3-study-desk.html` render real Hebrew corpus segments (`13` segments on D1, `67` collision-free *Ein Mishpat* entries on D2), open below-span Citation Slips with hidden Layer 2 until tab activation, pin comparisons beside D3, toggle Sepia/Nikud, and emit `0` console/page errors.
- Full Live-UI Playwright Suite (`npx playwright test`) and `uv run python scripts/verify_docs.py` verified clean before final commits.
