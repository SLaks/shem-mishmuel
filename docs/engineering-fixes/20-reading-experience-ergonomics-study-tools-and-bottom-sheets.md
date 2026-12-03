# 20 — Reading Experience Ergonomics, Active Study Tools, Full-Text Search & Swipeable Bottom Sheets

## Summary

Upgrades the interactive *Shem MiShmuel* web reader (`web/index.html`, `web/styles.css`, `web/app.js`) with modular frontend subsystems (`web/bottom-sheet.js`, `web/study-store.js`, `web/sw.js`) bundled via Vite (`vite.config.js`, `package.json`, `tinygesture`):

- **Ergonomics & Display Presets**: Adds Focus Mode (`F` to collapse the desktop ToC), three-theme cycling (`light` Parchment / `sepia` / `dark`), Makor typeface switcher (`SBL Hebrew` / `David Libre` / `Frank Ruhl Libre`), line-height & width density presets (`compact` / `standard` / `spacious`), inline *rashei tevos* expansion toggle (`data-inline-rt`), and Quiet Markup mode (`data-quiet-markup`) persisted in `localStorage`.
- **Orientation & Parallel Reading**: Adds a sticky reading progress bar (`#reading-progress-bar`), a live segment mini-outline (`#maamar-mini-outline`), a dockable side-by-side "Ayen Bifnim" drawer (`>= 1280px` via `.workspace.drawer-docked`), prev/next citation stepping (`[` / `]`), hover citation previews (`#preview-popover`), and a navigation return-trail breadcrumb.
- **Active *Chaburah* Study & Power Navigation**: Adds client-side `localStorage` persistence (`web/study-store.js`) for learned discourses, segment bookmarks, personal margin notes, phrase highlights, and "Continue Reading" resume, plus JSON export/import, guided *Kinyan* pinned *Kushya* + Reveal All/Reset controls, nikud-insensitive full-text corpus search (`Ctrl/Cmd+K`), keyboard shortcuts (`J`/`K`, `Shift+ArrowLeft`/`Shift+ArrowRight`, `?`), copy-with-attribution, and customizable print options.
- **Offline PWA & Swipe-to-Dismiss Bottom Sheets**: Adds `web/sw.js` for offline reading and integrates `TinyGesture` (`web/bottom-sheet.js`) so mobile bottom sheets (`#source-drawer` and `#modal-card` at `<= 640px`) dismiss smoothly on swipe-down when scrolled to the top or dragged from the header handle.

---

## Details

1. **Vite Build & Static Data Bridge (`vite.config.js`)**:
   - Configures Vite (`root: "web"`, `build.outDir: "dist"`) with `shemStaticPlugin()` to serve `/data/*` directly in dev and copy static fonts/icons/manifest/`sw.js`, runtime `data/` JSON files, `404.html` SPA fallback, `CNAME`, and `.nojekyll` into `dist/` on build.
   - Updates `web/app.js` to resolve `APP_BASE_URL` via `import.meta.env.BASE_URL` so `/data/*` fetches work identically from bundled `/assets/` chunks and direct static serving.

2. **Bottom-Sheet Swipe-to-Dismiss (`web/bottom-sheet.js`)**:
   - Uses `TinyGesture` (`tinygesture` npm package) on `#source-drawer` and `#modal-card`.
   - `panstart` only enables dragging when `window.innerWidth <= 640` and either the touch starts on `.drawer-header` / `.modal-header` or the scrollable body (`scrollEl.scrollTop <= 2`) is at the top.
   - `panmove` translates the sheet along `Y` and scales backdrop opacity; `panend` dismisses if `dy > min(120, 0.28 * height)` or `velocityY > 8`, otherwise springs back cleanly.

3. **Non-Destructive Inline *Rashei Tevos* & Quiet Markup**:
   - `renderAnnotatedMakorHtml()` emits `<span class="rt-inline-exp">[expanded]</span>` at the final slice of each `rt` span (`bEnd === rt.char_end`), toggled purely via CSS (`[data-inline-rt="true"] .rt-inline-exp { display: inline; }`) without DOM re-rendering.

4. **Verification**:
   - `npm run build` compiles all `8` frontend modules into `dist/` cleanly with zero warnings.
   - `python scripts/verify_docs.py` and `python scripts/validate_data.py` pass after all edits.
