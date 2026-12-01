# 13 — Mobile-Accessible Table of Contents, Expandable Display Sheet & Responsive Sefer UI

## Summary

Makes the Table of Contents, view navigation tabs, display/language/font/theme preferences, provenance dialog, citation bottom sheet, and all reader/index cards fully accessible and overflow-free across mobile and tablet viewports (`320px`–`980px`). Eliminates an RTL flexbox scroll-clipping bug that pushed `#btn-mobile-toc` off-screen on phones, elevates `#toc-sidebar` out of `#view-reader` so the Table of Contents opens from every view (`/`, `/topics`, `/sources`, `/themes`) even on cold deep-link loads, replaces the hidden horizontally scrolling phone toolbar with a dedicated expandable `#toolbar-actions` display panel and 4-column view-tab grid, converts the citation drawer into a bottom sheet on phones, sets `16px` search inputs to prevent iOS Safari focus auto-zoom, and adds `inert`/`aria-hidden` focus trapping, `aria-pressed` states, and coordinated `body.overlay-open` scroll locking.

---

## Details

### 1. Root Causes Fixed

- **Unreachable `#btn-mobile-toc` in RTL Flexbox (`<= 640px`)**: `.toolbar-actions` previously contained `#btn-mobile-toc` alongside `#btn-audit-modal`, language toggles, Nikud/Punctuation toggles, font controls, and theme toggle with `justify-content: flex-end; overflow-x: auto; flex-wrap: nowrap;`. Under `<html dir="rtl">`, overflowing a `flex-end`-aligned container pushed inline-start buttons (`#btn-mobile-toc`, `#btn-audit-modal`, `#lang-switcher`) past the unreachable scroll edge, hiding the Table of Contents trigger entirely on phones.
- **ToC Trapped Inside `#view-reader` & Cold-Load Empty Tree**: Placing `#toc-sidebar` inside `#view-reader` caused it to become `display: none` when viewing `/topics`, `/sources`, or `/themes`—so tapping `#btn-mobile-toc` locked body scroll without showing any drawer—and cold-loading non-reader routes never ran `renderToc()`.
- **Premature ToC Dismissal & Clipping Tabs/Pills**: `applyRoute()` unconditionally called `closeMobileToc()`, closing the drawer whenever the user switched ToC grouping axis (`לפי שנים`, `זמנים וד׳ פרשיות`, `כותרות`). Meanwhile `.main-tabs` hid tabs 3–4 off-screen with hidden scrollbars, `#trust-pill-text` disappeared (`display: none`), `.top-bar` height varied above hardcoded `top: 60px` / `scroll-margin-top: 84px` / `readingLine = 130` offsets, and search fields `< 16px` triggered iOS Safari auto-zoom.

### 2. Responsive Header, Universal ToC Drawer & Expandable Display Controls ([index.html](../../web/index.html), [styles.css](../../web/styles.css), [app.js](../../web/app.js))

- **Dedicated Top-Row Mobile Triggers**: Extracted `#btn-mobile-toc` into `.header-start` with an inline SVG icon and localized `"תוכן"` / `"Contents"` label, paired with `#btn-mobile-controls` (`"תצוגה"` / `"Display"`). On viewports `<= 390px`, `.brand-emblem` hides cleanly so both buttons and the brand title remain visible without truncation down to `320px`.
- **4-Column View Navigation Without Hidden Overflow**: Replaced horizontally scrolling `.main-tabs` on `<= 980px` with an explicit `repeat(4, minmax(0, 1fr))` grid and compact stacked `.tab-label-short` labels (`עיון` / `נושאים` / `מקורות` / `חבורות` in Hebrew; `Reader` / `Topics` / `Sources` / `Pathways` in English) at `>= 40px`–`44px` tap targets.
- **Expandable Display, Language & Provenance Panel**: On `<= 980px`, `#btn-mobile-controls` toggles `#toolbar-actions.mobile-open` as a 2-column dropdown sheet below `.top-bar` exposing Nikud, Punctuation, `עב`/`EN`, `א−`/`א+`, Light/Dark theme with visible text label (`#theme-toggle-label`), and the full `#btn-audit-modal` trust pill (`#trust-pill-text` restored). Toggling reading preferences keeps the panel open; clicking `#btn-audit-modal`, clicking outside, pressing `Escape`, or navigating closes it cleanly.
- **Universal Workspace `#toc-sidebar`**: Moved `#toc-backdrop` before `.workspace` (`data-active-view`) and `#toc-sidebar` into `.workspace` as a sibling of all `.view-panel` sections. On desktop (`> 980px`), `#toc-sidebar` remains sticky (`top: var(--topbar-h, 60px)`) in Reader and hidden on index views; on `<= 980px`, `#toc-sidebar` opens as a full-height `100dvh` slide-over dialog across all 4 views, populates `#toc-tree` lazily if opened on a cold non-reader route, switches `.axis-tab` in-place via a 2x2 grid (`>= 38px` tabs, `16px` search inputs) without dismissing the drawer, and closes automatically when selecting any `.toc-maamar-btn`.

### 3. Touch Ergonomics, Bottom-Sheet Drawer, Scroll-Lock & Accessibility

- **Bottom-Sheet Citation & Audit Drawer (`<= 640px`)**: Transformed `#source-drawer` (`role="dialog"`, `aria-modal="true"`) into a rounded `86dvh` bottom sheet on phones with a drag-pill header indicator, safe-area inset padding, and removed inline `color:#fff;` on `.kinyan-reveal-btn.ext-link` so dark-theme button contrast stays legible.
- **Dynamic Header Measurement & Card Wrapping**: Added `syncTopBarHeight()` with `ResizeObserver` updating `--topbar-h`, `detectVisibleReaderPosition()`, and `showRtPopover()` top clearance; wrapped `.mavo-box-header`, `.segment-gutter`, `.iyun-actions`, `.kushya-card`, `.locus-chip`, and `min(480px, 100%)` `.themes-grid` tracks so zero elements overflow horizontally; and prevented empty desktop sidebar tracks in `@media print`.
- **Keyboard, Focus & Screen-Reader Hygiene**: Added `syncMobileTocA11y()` (`inert`, `aria-hidden`, `role="dialog"`, `aria-modal="true"` when closed/open on `<= 980px`), `aria-pressed` synchronization on Nikud/Punctuation/Language toggles, unified `syncBodyScrollLock()` (`body.overlay-open`), `Escape` focus restoration, and `/` mobile search auto-open.

### 4. Verification

- Verified `web/app.js` and `web/router.js` syntax via `node --check`.
- Verified live rendered layout and interactive workflows in headless Microsoft Edge via CDP across `320x568`, `360x740`, `375x812`, `414x896`, `768x1024`, and `1280x800` viewports, `he`/`en` languages, `light`/`dark` themes, and all 4 routes (`/`, `/topics`, `/sources`, `/themes`) with zero horizontal overflow and zero console/page errors.
- Verified `python scripts/validate_data.py` (`ALL CHECKS PASSED!`) and `python scripts/verify_docs.py` (`DOCS CHECK PASSED!`).
