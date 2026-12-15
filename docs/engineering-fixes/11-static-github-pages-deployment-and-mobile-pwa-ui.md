# 11 — Static GitHub Pages Deployment, Vector Sefer Icons & Mobile PWA UI

## Summary

Eliminates any dependency on the local Python server at runtime and ships an isolated, push-triggered GitHub Pages deployment to `shem-mishmuel.slaks.net` paired with authentic `FrankRuehl` Hebrew favicon/PWA assets, dynamic Chrome `theme-color` syncing, and responsive touch-friendly UI refinements. The static site bundle publishes only `web/` assets and runtime `data/` shards (`102` JSON files plus web assets, excluding `scripts/`, `local_db/`, `schema/`, `docs/`, and `.agents/`), uses relative `./` fetches with bounded `12`-way shard concurrency, and fixes mobile Table of Contents drawer stacking, header overflow, and edge-clipping *rashei tevos* tooltips.

---

## Details

### 1. Zero-Backend Static Staging & GitHub Actions Pipeline

- **Runtime Independence**: Inspection of `scripts/serve.py` (later removed in favor of Vite; see [Note 20](./20-reading-experience-ergonomics-study-tools-and-bottom-sheets.md)) and `app.js` confirmed that the Python server performed zero server-side rendering, database queries, or API computation—it only mapped `/` to `web/` and `/data/` to `data/`. All authoring, Sefaria SQLite FTS5 indexing, vocalization, and blind verification run offline in `scripts/` and emit prebuilt JSON files under `data/`.
- **Minimal Published Artifact**: `deploy-pages.yml` (superseded by [ci.yml](../../.github/workflows/ci.yml); see [Note 56](./56-github-actions-ci-cd-consolidation-and-pages-deploy-fix.md)) runs on pushes to `main` (and `workflow_dispatch`), validates the corpus with `python3 scripts/validate_data.py`, and stages `_site/` containing exclusively `web/.`, runtime `data/` (`manifest.json`, `toc.json`, `themes.json`, `indexes/`, `audits/`, `maamarim/`), `CNAME` (`shem-mishmuel.slaks.net`), and `.nojekyll`. Non-runtime directories (`scripts`, `local_db`, `schema`, `docs`, `.agents`, `.git`) are explicitly verified absent before `actions/upload-pages-artifact@v3` and `actions/deploy-pages@v4`.
- **Relative URL Portability & Bounded Concurrency**: Replaced all leading-slash `fetchJson("/data/...")` calls in `app.js` with `dataUrl(...)` (`./data/...`) so the app functions identically at domain roots, subpath previews, and `scripts/serve.py`. Updated `ensureAllMaamarimLoadedForQuestions()` from an unbounded `96`-request `Promise.all` burst to a `12`-worker pool to prevent mobile connection throttling when opening the Questions or Halacha Bridges tabs. Added a `hashchange` listener for browser back/forward navigation across discourses.

### 2. Embedded-Glyph Sefer Favicon, ICO & PWA Manifest

- **Vector & Multi-Resolution Icon Suite**: Generated [favicon.svg](../../public/favicon.svg), multi-resolution `16x16` + `32x32` [favicon.ico](../../public/favicon.ico), iOS full-bleed `180x180` [apple-touch-icon.png](../../public/icons/apple-touch-icon.png), `192x192` [icon-192.png](../../public/icons/icon-192.png), `512x512` [icon-512.png](../../public/icons/icon-512.png), and Android adaptive safe-zone `512x512` [icon-maskable-512.png](../../public/icons/icon-maskable-512.png) with matching [site.webmanifest](../../public/site.webmanifest).
- **Zero-System-Font SVG Typography**: Extracted Bezier glyph contours directly from Windows `FrankRuehl` Bold via `.NET System.Drawing.Drawing2D.GraphicsPath` with `DirectionRightToLeft` formatting for the monogram `ש״מ` (`U+05E9` + `U+05F4` + `U+05DE`) in warm ivory (`#fffdf9`) framed by a double gold border (`#d9b872` / `#9a6f1e`) over deep royal navy (`#1b365d`). Embedding raw `<path>` curves in `favicon.svg` ensures identical Hebrew serif letterforms on Android, iOS, macOS, and Linux without external font files.
- **Local Server MIME Coverage**: Extended `SeferRequestHandler.guess_type()` in `scripts/serve.py` (later superseded by Vite's built-in MIME handling) with explicit MIME headers for `.webmanifest`, `.svg`, `.ico`, and `.png`.

### 3. Chrome `theme-color`, Preference Persistence & Mobile UX

- **Anti-FOUC Theme & Chrome Address Bar Sync**: Added `<meta name="theme-color" id="meta-theme-color" content="#f6f1e7" />`, `<meta name="color-scheme" content="light dark" />`, `viewport-fit=cover`, Apple/Web App meta tags, and a synchronous head script in [index.html](../../index.html) that restores `sm_theme` (defaulting to `prefers-color-scheme`) and `sm_font_scale` before first paint. In `app.js`, `applyTheme()` keeps `#meta-theme-color` synchronized (`#f6f1e7` light parchment / `#1b1916` dark mode), follows OS color-scheme changes when no explicit preference is saved, and persists `sm_theme`, `sm_show_nikud`, and `sm_font_scale` alongside `sm_ui_lang` and `sm_show_punct` in `localStorage`.
- **Mobile Navigation & Touch Acronym Popovers**: Fixed a layout bug in [styles.css](../../web/styles.css) where the sticky top bar overlapped the old `top: 56px` mobile ToC drawer; `#toc-sidebar` now slides in full-height (`100dvh`, `z-index: 65`) with a `#toc-backdrop` overlay, explicit `#btn-close-toc`, `aria-expanded` sync, body scroll lock, and safe-area inset padding. Added a compact `<= 640px` phone layout with horizontally scrollable top controls, a 3-column study-mode selector, and `text-align: start` on narrow passages. Scoped CSS `.rt-abbr:hover::after` tooltips to `@media (hover: hover)` and added a fixed, viewport-clamped `#rt-popover` triggered by tap/keyboard (`Enter`/`Space`) on `.rt-abbr` spans (stopping propagation so acronyms inside `.cit-phrase` underlines expand cleanly without unintentionally opening the citation drawer).

### 4. Verification

- Verified `python scripts/validate_data.py` (`ALL CHECKS PASSED!`) and `python scripts/verify_docs.py` (`DOCS CHECK PASSED!`).
- Visually inspected `icon-512.png`, `icon-maskable-512.png`, and `apple-touch-icon.png` to confirm right-to-left `ש״מ` glyph ordering and maskable safe-zone margins, validated `favicon.svg` XML, `favicon.ico` binary directory headers, PNG `IHDR` dimensions, and `site.webmanifest` JSON paths.
- Staged an isolated static `_site_test` mirror (`web/` + runtime `data/` + `CNAME` + `.nojekyll`, zero Python/pipeline files) and probed all HTML, JS, CSS, icon, manifest, and JSON endpoints via HTTP 200 checks.
