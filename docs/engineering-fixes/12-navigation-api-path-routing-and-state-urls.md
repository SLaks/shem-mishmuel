# 12 — Navigation API Path Routing, Full Refresh State Persistence & Hyperlink Navigation

## Summary

Replaces fragment-only (`#maamar_id`) URLs with a full path-and-query client-side router ([router.js](../../web/router.js)) built on the native browser **Navigation API** (`window.navigation`) and **`URLPattern`** (with a History API + RegExp fallback for older browsers). Every view, discourse, paragraph (`seg_index`), sub-paragraph (`sub_index`), open footnote or blind-audit drawer, provenance modal, highlighted *kushya*, study mode (`elucidated` / `pure` / `kinyan`), revealed *Kinyan* cards/segments, Table of Contents axis, search filter, Topics subtab, Sources corpus filter, and focused Thematic Pathway is encoded directly in the URL so refreshing the browser or navigating Back/Forward restores the full application state. Deep links work seamlessly across local Vite serving ([vite.config.js](../../vite.config.js), originally `scripts/serve.py`) and GitHub Pages ([deploy-pages.yml](../../.github/workflows/deploy-pages.yml)) via root-absolute asset URLs and an identical `404.html` SPA entrypoint.

---

## Details

### 1. Path & Query State Schema ([router.js](../../web/router.js))

- **Semantic Paths**:
  - `/` — Default reader home (first discourse in `data/toc.json`, canonicalizing legacy `/#<maamar_id>` hashes via `history.replaceState` on boot).
  - `/maamar/:maamarId`, `/maamar/:maamarId/:seg`, `/maamar/:maamarId/:seg/:sub` — Discourse reader with optional 1-based paragraph and sub-paragraph coordinates (gracefully falling back to `#seg-:seg` when modern punctuation/sub-segments are toggled off).
  - `/topics` and `/topics/:subtab` (`concepts`, `questions`, `bridges`).
  - `/sources` and `/sources/:corpus` (`all` or any `corpus_id`).
  - `/themes` and `/themes/:themeId`.
- **Canonical Query Parameters**:
  - Reader view serializes `footnote=<num>` (or `audit=<audit_id>`, mutually exclusive), `kushya=<kushya_id>`, `mode=pure|kinyan`, `revealed=mavo,2,5` (sorted numeric tokens), `axis=year|occasions|headers`, and `q=<search>`, omitting default values for crisp URLs.
  - Topics and Sources views serialize `q=<search>`.
  - Any view serializes `modal=provenance` when the Provenance & Blind Verification dialog is open.
- **Dual Matcher Support**: Uses native `new URLPattern({ pathname })` where supported (Chromium/Edge/Node 24+) and falls back transparently to matching RegExp patterns when `URLPattern` is unavailable.

### 2. Navigation API Integration & Edge-Case Safeguards ([router.js](../../web/router.js), [app.js](../../web/app.js))

- **Scroll & Focus Control (`scroll: "manual"`, `focusReset`)**:
  - `window.navigation`'s `navigate` event listener intercepts same-origin non-asset app URLs (`isAppUrl()` excludes `/data/*` and static file extensions) with `scroll: "manual"` so programmatic paragraph/theme scrolling (`scroll-margin-top: 84px` in [styles.css](../../web/styles.css)) and stay-in-place drawer/modal opens never collide with browser scroll restoration.
  - Silent state-sync navigations (`source: "scroll-sync"`, `"search-input"`, `"reveal"`) pass `focusReset: "manual"` and return synchronously from `applyRoute()` so typing in `#toc-search`, `#topic-search`, or `#source-search` never loses keyboard focus or triggers a navigation spinner.
  - Rapid superseded navigations attach `.catch(() => {})` on `.committed` and `.finished` promises and check `AbortSignal.aborted` after async shard or `audits.json` fetches (`await state.auditsReady` before restoring `?footnote=` or `?audit=` drawers on cold refresh).
- **Debounced Paragraph Scroll-Spy**: Scrolling through a discourse updates `/maamar/:maamarId/:seg/:sub` via `{ replace: true, info: { source: "scroll-sync" } }` after a `180ms` debounce, suppressed for `900ms` during programmatic jumps so smooth-scrolling animations never overwrite the target segment.

### 3. Root-Absolute Assets & Static SPA Fallback ([index.html](../../index.html), [site.webmanifest](../../public/site.webmanifest), [vite.config.js](../../vite.config.js), [deploy-pages.yml](../../.github/workflows/deploy-pages.yml))

- Updated stylesheet, script, icon, and manifest references in [index.html](../../index.html) and [site.webmanifest](../../public/site.webmanifest) from relative `./` to root-absolute `/...`, and resolved `dataUrl(...)` against `new URL("./", import.meta.url)` so nested URLs such as `/maamar/vayeshev-5671-01/4/2` never resolve assets relative to `/maamar/...`.
- Updated `SeferRequestHandler.translate_path()` in `scripts/serve.py` (later removed in favor of Vite's native `appType: "spa"` fallback; see [Note 20](./20-reading-experience-ergonomics-study-tools-and-bottom-sheets.md)) with path-containment validation and extension-based static asset detection (`STATIC_ASSET_EXTS`) so any non-asset deep link falls back to `index.html` while missing `.js`/`.css`/`.json`/icon files still return HTTP `404`.
- Updated [deploy-pages.yml](../../.github/workflows/deploy-pages.yml) to mirror `dist/index.html` as `dist/404.html` (via `vite.config.js`) and deploy `dist/` to GitHub Pages.

### 4. Semantic Hyperlink Conversion ([index.html](../../index.html), [app.js](../../web/app.js), [styles.css](../../web/styles.css))

- Converted all static navigation buttons and brand triggers (`#brand-home`, `.main-tab`, `#btn-audit-modal`, `.axis-tab`, `.study-mode-btn`, `.subtab-btn`) and all dynamic navigation links/cards (`.toc-maamar-btn`, `.seg-num-pill`, `.sub-seg-pill`, `.kushya-card`, `.cit-sup`, `.cit-phrase`, `.heara-item`, `[data-par-audit]`, `.locus-chip`, `.index-card-link` in Questions/Bridges, `.pill-filter`, `.pathway-step`, and `.theme-title-link`) to semantic `<a href="...">` hyperlinks intercepted natively by `window.navigation` (or delegated click fallback) while keeping right-click, open-in-new-tab, and browser link previews intact.
- Preserved `<button type="button">` strictly for non-navigation preference toggles (`עב`/`EN`, Nikud, Punctuation, Font +/-, Light/Dark theme), actions (Print), mobile ToC open/close, dialog/drawer `✕` dismiss controls, and in-place Kinyan/Pure disclosure (`[data-reveal]`).
- Added `syncStaticLinkHrefs()` so static navigation chrome, ToC links, footer prev/next links, audit buttons, and source corpus pills continuously reflect active reading position, search queries, and study preferences.
- Added `e.preventDefault(); e.stopPropagation();` on `.rt-abbr` click handlers so tapping an abbreviation nested inside `<a class="cit-phrase">` expands the acronym popover without triggering the outer citation hyperlink.
- Replaced `button[dir="ltr"].*` rules in [styles.css](../../web/styles.css) with class-based `[dir="ltr"]` selectors and explicit link resets (`text-decoration: none;`, explicit `color` inheritance) to prevent browser default link styling or `:visited` color bleed.

### 5. Verification

- Verified JavaScript syntax with `node --check web/router.js` and `node --check web/app.js`.
- Verified `URLPattern` and RegExp fallback route parsing, lossless `buildUrl` -> `parse` round-trips, `window.navigation` interception (`scroll: "manual"`, `focusReset: "manual"`, `AbortError` handling), and History API `<a>` click interception via an automated Node v24 test suite.
- Verified `renderAnnotatedMakorHtml()` across all `96` maamarim (`635` segments, all `4` `Nikud x Punctuation` modes) confirms zero nested `<a>` tags and valid citation `href` attributes.
- Verified `scripts/serve.py` HTTP `200` responses for `/`, `/router.js`, `/app.js`, `/data/manifest.json`, and deep links (`/maamar/...`, `/topics/...`, `/sources/...`, `/themes/...`) alongside `404` on missing static assets.
- Verified `python scripts/validate_data.py` (`ALL CHECKS PASSED!`) and `python scripts/verify_docs.py` (`DOCS CHECK PASSED!`).
