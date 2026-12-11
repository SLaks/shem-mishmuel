# 20 — Reading Experience Ergonomics, Active Study Tools, Full-Text Search & Swipeable Bottom Sheets

## Summary

Upgrades the interactive *Shem MiShmuel* web reader ([index.html](../../index.html), [styles.css](../../web/styles.css), [app.js](../../web/app.js)) with modular frontend subsystems ([bottom-sheet.js](../../web/bottom-sheet.js), [study-store.js](../../web/study-store.js), [sw.js](../../public/sw.js)), removes the legacy Python static server (`scripts/serve.py`), and adopts Vite's standard root `index.html` + `public/` layout ([vite.config.js](../../vite.config.js), [package.json](../../package.json), [deploy-pages.yml](../../.github/workflows/deploy-pages.yml)) for local `dev`/`preview` and GitHub Pages deployment:

- **Ergonomics & Display Presets**: Adds Focus Mode (`F` to collapse the desktop ToC), three-theme cycling (`light` Parchment / `sepia` / `dark`), Makor typeface switcher (`SBL Hebrew` / `David Libre` / `Frank Ruhl Libre`), line-height & width density presets (`compact` / `standard` / `spacious`), inline *rashei tevos* expansion toggle (`data-inline-rt`), and Quiet Markup mode (`data-quiet-markup`) persisted in `localStorage`.
- **Orientation & Parallel Reading**: Adds a sticky reading progress bar (`#reading-progress-bar`), a live segment mini-outline (`#maamar-mini-outline`), a dockable side-by-side "Ayen Bifnim" drawer (`>= 1280px` via `.workspace.drawer-docked`), prev/next citation stepping (`[` / `]`), hover citation previews (`#preview-popover`), quoted-phrase and *diyuk* highlighting in longer citation drawers plus centered hover previews ([citation-highlight.js](../../web/citation-highlight.js), subsequently migrated to build-time precomputed spans in [Note 26](./26-precomputed-citation-highlight-spans.md)), and a navigation return-trail breadcrumb.
- **Active *Chaburah* Study & Power Navigation**: Adds client-side `localStorage` persistence (`web/study-store.js`) for learned discourses, segment bookmarks, personal margin notes, phrase highlights, and "Continue Reading" resume, plus JSON export/import, guided *Kinyan* pinned *Kushya* + Reveal All/Reset controls, nikud-insensitive full-text corpus search (`Ctrl/Cmd+K`), keyboard shortcuts (`J`/`K`, `Shift+ArrowLeft`/`Shift+ArrowRight`, `?`), copy-with-attribution, and customizable print options.
- **Offline PWA & Swipe-to-Dismiss Bottom Sheets**: Adds `public/sw.js` for offline reading (registered only under `import.meta.env.PROD` so Vite dev HMR is never cached) and integrates `TinyGesture` (`web/bottom-sheet.js`) so mobile bottom sheets (`#source-drawer` and `#modal-card` at `<= 640px`) dismiss smoothly on swipe-down when scrolled to the top or dragged from the header handle.

---

## Details

1. **Vite-Only Build, Dynamic `import()` Data Bundling & Pages Simplification ([vite.config.js](../../vite.config.js), [deploy-pages.yml](../../.github/workflows/deploy-pages.yml))**:
   - Deleted `scripts/serve.py` so `npm run dev` (Vite dev server on default port `5173`), `npm run build`, and `npm run preview` are the sole local serving and build entrypoints.
   - Moved `index.html` to the repository root (referencing `/web/styles.css` and `/web/app.js`) and placed unbundled static files (`favicon.ico`, `favicon.svg`, `site.webmanifest`, `sw.js`, `fonts/`, `icons/`, `CNAME`, `.nojekyll`) under `public/`. Using Vite's default `root`, `publicDir: "public"`, `base: "/"`, and `appType: "spa"` removes all custom dev `/data` middleware, removes manual web-asset copy loops, eliminates the 6 duplicate hashed font/icon/manifest copies previously emitted into `dist/assets/` when `publicDir: false` was set, and keeps `/fonts/SBL_Hbrw.ttf` and manifest URLs aligned with `public/sw.js`.
   - Replaced `dataUrl()` / `fetchJson()` runtime `fetch()` calls in `web/app.js` with `import.meta.glob("/data/**/*.json", { import: "default" })` (`loadData()`), so Vite transforms, minifies (`JSON.parse(...)`), code-splits, and content-hashes all `167` JSON files under `data/` into lazy `/assets/*.js` chunks (eliminating `fs.cpSync("data", "dist/data")` from `vite.config.js`, and removing the `/data/` network-first branch and `CACHE_URLS` handler from `public/sw.js` with `CACHE_NAME = "sm-sefer-v2"`).
   - Reduced `vite.config.js` to ignoring `**/local_db/**` in the file watcher, pinning `optimizeDeps.entries` to `["index.html"]` (skipping the 5,081-file `local_db/` tree), and running an `apply: "build"` `closeBundle()` hook that copies `dist/index.html` to `dist/404.html`.
   - Updated `web/app.js` to read `import.meta.env.BASE_URL` directly, drive `#btn-cache-offline` progress via 12-way dynamic `import()` chunk preloading, and gate Service Worker registration behind `import.meta.env.PROD`. Simplified `.github/workflows/deploy-pages.yml` into a single `deploy` job (`npm ci` -> `python3 scripts/validate_data.py` -> `npm run build` -> upload/deploy `dist/`).

2. **Bottom-Sheet Swipe-to-Dismiss (`web/bottom-sheet.js`)**:
   - Uses `TinyGesture` (`tinygesture` npm package) on `#source-drawer` and `#modal-card`.
   - `panstart` only enables dragging when `window.innerWidth <= 640` and either the touch starts on `.drawer-header` / `.modal-header` or the scrollable body (`scrollEl.scrollTop <= 2`) is at the top.
   - `panmove` translates the sheet along `Y` and scales backdrop opacity; `panend` dismisses if `dy > min(120, 0.28 * height)` or `velocityY > 8`, otherwise springs back cleanly.

3. **Non-Destructive Inline *Rashei Tevos* & Quiet Markup**:
   - `renderAnnotatedMakorHtml()` emits `<span class="rt-inline-exp">[expanded]</span>` at the final slice of each `rt` span (`bEnd === rt.char_end`), toggled purely via CSS (`[data-inline-rt="true"] .rt-inline-exp { display: inline; }`) without DOM re-rendering.

4. **Quoted-Phrase & *Diyuk* Rendering + Centered Hover Previews ([citation-highlight.js](../../web/citation-highlight.js), [app.js](../../web/app.js), [styles.css](../../web/styles.css))**:
   - Initially implemented client-side local alignment (`findQuotedSpans`), then migrated to precomputed build-time `quote_spans` and `diyuk_span` offsets ([Note 26](./26-precomputed-citation-highlight-spans.md)) leaving a `5,617`-byte (`1,859` bytes gzipped) zero-CPU thin renderer (`normalizeExcerptSpans`, `normalizeDiyukSpan`, `highlightCitationExcerpt`, and `buildCenteredExcerptPreview`).
   - Sweeps sorted boundaries of quote and *diyuk* spans to emit flat non-crossed `<mark class="cit-quote-mark">`, `<mark class="diyuk-mark">`, and `<mark class="cit-quote-mark diyuk-mark">` elements in soft brand-navy/gold washes (`box-decoration-break: clone`) leaving below-baseline *nikud* and *ta'amim* unobstructed, and centers `#preview-popover` (`<= 200` chars) around late-buried highlighted phrases.

5. **Verification**:
   - `npm run build` transforms `177` modules into `dist/` (including code-split JSON data chunks with zero `dist/data/` copy and zero duplicate hashed static files).
   - `node --test tests/js/citation-highlight.test.ts` passes all `4` unit and full-corpus rendering tests (`0` failures).
   - Direct Node ES-module `import()` checks confirm built chunks (`manifest-*.js`, `toc-*.js`, `audits-*.js`, `vayeshev-5671-01-*.js`) execute and return exact `.default` payloads, while Vite dev `middlewareMode` transform checks verify all `167` `/data/**/*.json` modules resolve through `import.meta.glob`.
   - `python scripts/verify_docs.py` and `python scripts/validate_data.py` pass after all edits.
