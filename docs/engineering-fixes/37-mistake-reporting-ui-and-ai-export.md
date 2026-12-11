# 37 — Mistake Reporting UI, Local Collection Queue & AI-Ready Prompt Export

## Summary

Adds a bilingual (`he` / `en`) Mistake Reporting & Collection UI across the *Shem MiShmuel* web application ([web/mistake-store.js](../../web/mistake-store.js), [web/app.js](../../web/app.js), [index.html](../../index.html), [web/styles.css](../../web/styles.css)) so readers can flag issues from any passage, text selection, citation/parallel/self-reference drawer, or pinned inline tooltip with an explicit category and optional string context, persist them locally in `localStorage` (`sm_mistakes_v1`), manage the queue (filter, edit, delete, clear, JSON export/import), and copy a structured Markdown report (`formatMistakesForPrompt`) ready to paste directly into an AI coding session.

## Details

### 1. Client-Side Store & AI Prompt Formatter (`web/mistake-store.js`)
- Isolated as a zero-DOM ES module accepting an optional `storage` handle so all CRUD, normalization, and formatting invariants run directly under `node --test` ([tests/js/mistake-store.test.ts](../../tests/js/mistake-store.test.ts)).
- Defines `8` canonical mistake categories (`nikud`, `rashei_tevos`, `citation`, `typo`, `gloss`, `parallel`, `punctuation`, `other`) with Hebrew and English labels (`MISTAKE_CATEGORIES`, `getMistakeCategoryLabel`).
- Stores normalized records (`id`, `category`, `selectedText`, `context`, `location`, `createdAt`, `updatedAt`) under `sm_mistakes_v1`, capturing structured location context (`view`, `urlPath`, `maamarId`, `maamarHeaderHe`, `segIndex`, `subIndex`, `targetType`, `targetId`, `targetRef`, `targetSnippet`) plus DOM and source-raw selection locators (`containerType`, `charStart`, `charEnd`, `rawCharStart`, `rawCharEnd`, `occurrenceIndex`, `occurrenceTotal`, `prefix`, `suffix`) while keeping both `selectedText` and `context` strictly optional.
- `locateSelectionInSource()` maps vocalized/punctuated reader selections back to exact character offsets inside `segments[].source_raw` (disambiguating repeated phrases via surrounding `prefix`/`suffix` context or occurrence index), and `formatMistakesForPrompt()` serializes collected entries into numbered Markdown bullets containing `[category]`, exact `maamar_id` + segment/sub-segment coordinates, relative URL, target/offset metadata, backtick-safe `selectedText` with `(around: ...)` context, and optional `context`.
- `exportMistakesJson()` and `importMistakesJson()` provide schema-checked backup export and ID-deduplicated merge/replace import.

### 2. Five Contextual Entry Points, Selection Preservation & Pinned-Popover Isolation (`web/app.js`, `index.html`, `web/styles.css`)
- **Active Selection Prepopulation Across All Triggers**: A capture-phase `pointerdown` listener snapshots active DOM selections (`captureDomSelection()`, skipping `.cit-sup`, `.rt-inline-exp`, `.typo-inline-sugg`, and `[aria-hidden='true']`) before button focus can clear the selection, so clicking the top-bar `🚩`, segment gutter `🚩`, drawer report button, floating selection toolbar, or pressing `R` prepopulates the Selected Text field and attaches offset/raw/occurrence identification chips.
- **Top Toolbar & Keyboard Shortcut (`R`)**: `#btn-open-mistakes` displays a live `#mistakes-count-badge` when items exist (`syncMistakeCountBadge()`) and opens the Report tab when text is selected or the queue is empty, or the Queue tab when non-empty with no active selection; `R` opens the report form when no text input/textarea/select is focused (`openMistakeModal()`).
- **Segment Gutter (`🚩`)**: Each non-header segment in `.seg-gutter-tools` exposes a `[data-report-seg]` button highlighted when that segment already has saved reports (`getSegmentMistakeCount()`).
- **Text Selection Toolbar**: Lowers minimum selection length from `4` to `2` characters (enabling short 2-letter Hebrew words with vocalization errors) and adds `#sel-report-mistake` with dynamic `offsetWidth`-clamped horizontal positioning.
- **Drawers & Inline Iyun Cards**: Citation, Unavailable-Source, Parallel, and Self-Reference drawers plus inline Tier-1 `.iyun-card` rows include `[data-report-drawer]` / `[data-report-parallel]` triggers that pre-select `citation` or `parallel` and pre-fill target ref/ID and excerpt context.
- **Pinned `#rt-popover`**: Hover tooltips (`pin === false`) remain `pointer-events: none` without extra chrome, while click/Enter-pinned popovers (`pin === true`, `.is-pinned`) append `#btn-popover-report` (`state.activePopoverMeta`) to auto-select `typo`, `rashei_tevos`, or `gloss`.

### 3. BiDi/Language Draft Preservation, Stacking Order & Mobile Ergonomics
- Switching `עב` / `EN` (`setUiLanguage()`) re-renders an open Mistake modal in place while preserving in-progress `state.mistakeDraft` category, quoted text, and context fields.
- Raises `.modal-backdrop` to `z-index: 90` (above `.source-drawer` at `70` and `.rt-popover` at `80`, below `.toast-banner` at `120`) so opening the Mistake modal directly from an active Citation/Parallel/Self-Ref drawer stacks the modal cleanly above the drawer without pointer interception.
- Queue clearing uses an inline two-step confirmation bar (`state.mistakeConfirmClear`) instead of `window.confirm()`, and `.mistake-textarea` enforces `16px` font size on viewports `<= 640px` to prevent iOS Safari zoom.
- Verified with `14` JS unit tests (`tests/js/mistake-store.test.ts`, `citation-highlight.test.ts`, `search-matcher.test.ts`), `vite build`, and the live Playwright UI test suite ([tests/ui/mistake-reporting.spec.js](../../tests/ui/mistake-reporting.spec.js)).
