---
name: shem-mishmuel-web-dev
description: Frontend architecture, TanStack Query self-deadlock prevention, BiDi/RTL CSS directionality (`:dir(rtl)`), multi-slice citation span highlighting, stacked nested citation slips, selection survival, pure `node --test` helpers, and Playwright E2E verification patterns for the React 19 + TypeScript UI under `web/`, `tests/js/`, and `tests/ui/`. Activate whenever adding, refactoring, debugging, or reviewing frontend code, styles, i18n, or UI tests in the Shem MiShmuel repository.
---

# Shem MiShmuel Web Development Guide

The interactive reader under `web/` is a **React 19 + strict TypeScript** application (`tsconfig.web.json`, ESLint zero-warning and zero-`innerHTML` rules, CSS Modules + `web/styles.css`) backed by `@tanstack/react-query` (`web/src/data/queries.ts`), `useSyncExternalStore` externalized stores (`web/src/state/appBridge.ts`, `web/src/reader/popoverStore.ts`), `node --test` unit tests (`tests/js/`), and framework-agnostic live-UI Playwright E2E tests (`tests/ui/`).

## Non-Negotiable Frontend Rules

1. **TanStack Query Cache Safety (Zero Self-Deadlocks)**
   - In `web/src/data/queries.ts`, helpers like `fetchMaamar(id, path)` wrap `queryClient.query({ queryKey: X, queryFn })`.
   - **Never** call `fetchMaamar(...)` (or any helper calling `queryClient.query` with the same `queryKey`) inside a `useQuery({ queryKey: X, queryFn })` hook. In TanStack Query v5, awaiting the same `queryKey` from inside its own `queryFn` deadlocks permanently in the loading state.
   - Always invoke the raw loader directly inside `useQuery`'s `queryFn` (for example `queryFn: () => loadData<Maamar>(shardPath)`), and write back to `actions.cacheMaamar?.(...)` only after data resolves.
   - Load secondary corpus/audit payloads lazily on demand (for example only when a `<details>` snippet row opens, not on initial mount).
   - Centralize `queryKey` and `queryFn` definitions with `queryOptions()` so hooks, prefetches, and cache updates share a single source of truth.
   - Never call `queryClient.getQueryData()` inside a component render body (it creates no reactive subscription); restrict it to imperative handlers/mutation callbacks and use `useQuery` with `select` for derived reactive UI state.
   - Express dependent queries declaratively via `queryKey` + `enabled` rather than imperatively calling `ensureQueryData` inside another `queryFn`.

2. **BiDi, Directionality Isolation & Arrows (`:dir(rtl)`, Never Hardcoded Arrows)**
   - `<html lang="he" dir="rtl">` stays `dir="rtl"` even when the UI switches to English (`data-ui-lang="en"`), while English containers set `dir="ltr"` locally.
   - **Never** write descendant CSS selectors such as `[dir="rtl"] .icon-directional` or `[dir="rtl"] .foo` to mirror chevrons, arrows, or directional layout: they match elements inside nested `dir="ltr"` subtrees and flip English `Prev`/`Next` arrows backwards (`> Prev` / `Next <`).
   - Always use the CSS `:dir(rtl)` pseudo-class (for example `.icon-directional:dir(rtl) { transform: scaleX(-1); }`) so directionality follows the element's nearest resolved `dir` ancestor.
   - **Never** hardcode directional arrow characters (`←`, `→`, `<-`, `->`) in JSX/TSX or force `dir="rtl"` on horizontal flow containers (such as lineage triads or shortest-path bridges) that render inside English `dir="ltr"` chrome. Use `<ArrowEndIcon />` (SVG with `.icon-directional`, mirrored automatically by `:dir(rtl)`) or explicit `uiLang === "en" ? "→" : "←"` for inline text, and **never** render ASCII arrows (`->`, `<-`) in user-facing UI.
   - **Distinguish spatial-anchor icons from text-direction icons**: because `<html dir="rtl">` persists in English mode, layout drawers anchored to a physical side of the viewport stay on that side in both Hebrew and English (`#toc-sidebar` stays on the right; `.sliding-pane-stack` / Study Desk stays on the left). Icons that depict a **physical viewport panel** (`CollapsePanelIcon`, `StudyDeskIcon`, `TocIcon`) MUST match the actual physical side where the panel sits and MUST **not** use `.icon-directional` (otherwise English `dir="ltr"` flips them backwards toward the wrong side). Reserve `.icon-directional` strictly for reading-flow icons (`ChevronStartIcon`, `ChevronEndIcon`, `ArrowEndIcon`, `ReturnTrailIcon`).
   - Keep Hebrew source titles, citations, excerpts, and *biur* text explicitly marked `dir="rtl"` when rendered inside English `dir="ltr"` chrome, and isolate inline LTR numbers/refs cleanly.
   - Prefer flow-relative CSS logical properties (`margin-inline-start`, `padding-inline`, `inset-inline-start`, `text-align: start`) over physical `left`/`right` declarations so `:dir(rtl)` overrides are reserved for directional icons/chevrons.
   - Use `dir="auto"` / `unicode-bidi: plaintext` (or `<bdi>`) on mixed-direction dynamic text fragments whose language is not statically known.

3. **Interactive Affordances & Display Labels (Zero Fake Clickability, Zero Raw Slugs)**
   - **Never** put `cursor: pointer` or interactive hover affordances (hover background, border-color shift, underline) on a base CSS class shared with non-clickable elements (`<div>`, `<span>`, `<section>`), such as `.kushya-card` rendered by `LabeledHebrewCard` in `ThemesView` or `.heara-item` stats rows in `ProvenanceModal`. Always scope `cursor: pointer` and `:hover` rules to actually interactive selectors (`a.foo, button.foo, .foo[role="button"], .foo[data-cit-id]`).
   - **Never** render raw lowercase internal slug IDs (`parsha_id`, `section_id`, `maamar_id` such as `vayeshev`) in user-facing UI. Always route section/parsha labels through `sectionTitleUi()` (which maps `SECTION_LABELS_EN` and falls back to Title Case instead of raw lowercase slugs).
   - **Never scroll on hover**: never call `scrollIntoView`, `window.scrollTo`, or `window.scrollBy` inside `onMouseEnter`, `onPointerEnter`, or `onMouseOver` handlers (e.g. River nodes). Hovering may only highlight; reserve programmatic scrolling for explicit clicks or keyboard activation.
   - **No duplicate headings under expansion toggles**: never render an identical heading (`<h3>` / `<h4>`) immediately below a `CollapsibleTopicSection` toggle or `<summary>` that already displays that same heading.
   - **Sticky viewport headers must scroll away with `.top-bar`**: never leave a horizontal `position: sticky` header/bar pinned to `top: var(--topbar-h, ...)` floating detached when `.top-bar.is-scroll-hidden` slides the main header off-screen. Prefer normal document flow for tall or mid-page filter/toolbar bars (such as `.topics-filter-bar`) so they scroll away naturally without jumping over hero content at low `scrollY` or consuming viewport height on scroll-up. If a slim top-of-workspace bar (such as `.graph-trail-bar` or `#reading-progress-bar`) must remain sticky, guarantee it sits above the `80px` `topThreshold` and pair it with `.top-bar.is-scroll-hidden ~ .workspace .<bar>` (`transition: transform 0.22s var(--ease-out); will-change: transform;` plus `prefers-reduced-motion: reduce`) using `translateY(calc(-1 * (var(--topbar-h, 48px) + <offset> + 100%)))` (plus `pointer-events: none`) to slide away with the main header. Internal scroll-container headers (`.toc-section-header` / `.toc-year-toggle` inside `#toc-tree`) and full-height side columns (`.toc-sidebar`, `.source-drawer`, `.sliding-pane-stack`, `.river-svg-scroll`) are exempt.

4. **Multi-Slice Citation Spans & Full-Span Highlighting**
   - `buildAnnotatedMakorNodes()` (`web/src/reader/makorSegments.ts`) performs an atomic boundary sweep: a single citation or self-ref often emits **multiple sibling** `<a class="cit-phrase">` slices (split by nested `.rt-abbr`, `.term-gloss`, `.text-typo`, `punct_edits`, or overlapping citations where `data-cit-id` holds the innermost citation while `data-cit-ids` holds every overlapping ID).
   - **Never** add `.cit-active` or `.cit-hover` only to the clicked `anchorEl`. Always sweep every `.cit-phrase` whose `data-cit-ids` (falling back to `data-cit-id`) includes the target `citation_id`, plus matching `.cit-sup[data-cit-id=...]`, `.self-ref-link[data-selfref-id=...]`, and `.ayen-od-link[data-par-id=...]`.
   - Use `getLastLineAnchorRect()` for below-span popup anchoring so multi-line phrases position cleanly.
   - Always project raw character offsets (`char_start`, `char_end`) into `source_nikud` using `buildRawToPointedMap()` so *maqaf* (`U+05BE`) and diacritic codepoints never drift.

5. **Stacked Nested Footnotes, Shared Entity/Dynasty Popups & Progressive Citation Slip UX**
   - Keep Layer 1 of `CitationSlip.tsx` focused on source ref, `VerificationSeal`, primary external action, and excerpt; keep metadata/witnesses/expounders/parallels/In Sefer/verification in Layer-2 `role="tablist"` tabs directly above the `role="tabpanel"`.
   - When a user clicks a nested footnote link from inside an open slip (`ChainChips`, header `chainCrumb`, or `Parallels` tab), **stack** the newest slip above previous context slips inside the single `#citation-slip` wrapper instead of replacing context:
     - Check plain left-click (`button === 0 && !ctrlKey && !metaKey && !shiftKey && !altKey`) before pushing.
     - Preserve per-card tab and expanded state keyed by entry key.
     - Deduplicate cycles (pop back if the target key already exists in `parents`) and bound stack depth (`MAX_STACK_PARENTS`).
     - Give every `<aside role="dialog">` a unique `aria-labelledby` ID (`citation-slip-title` on the active card, unique IDs on context cards).
     - Keep `id="citation-slip"` on the outer stack container so outside-click dismissal ignores clicks inside any stacked card.
     - Register `popNestedSlipIfAny()` in `popoverStore.ts` so `Escape` and the top card's Close button pop one level back to context before closing the whole stack.
   - **Shared Source / Maamar Snippet Popup (`EntitySnippetPopup`)**: whenever a UI chip represents a source or *maamar* (Compass, `/topics/node`, `/topics/*`, `/sources`, `GraphExplorerPanel`, `BacklinksFooter`, `CitationDrawerContent`, `BiureiMusagimSection`, or `DynastyMasterPopup` sample links), **always** reuse `web/src/components/common/EntitySnippetPopup.tsx` via `chipPopupHandlers.ts` (`handleMaamarChipClick` / `handleSourceChipClick`) and `web/src/state/entityPopupStore.ts` (`GlobalEntityPopupHost`). Never duplicate ad-hoc snippet popups!
     - Keep `href` on `<a>` chips and intercept only plain left-clicks so Ctrl/Cmd/middle-click keeps native new-tab behavior.
     - Lazy-load `sources.json` via `sourcesIndexQueryOptions()` (raw `loadData<SourcesDocument>` sharing `queryKeys.sources`, indexed via `WeakMap` in `web/src/lib/sourceSnippetLookup.ts`) and lazy-load target *maamar* shards via `maamarQueryOptions()` only when opened/needed (with `expounderContext` fallback to `citations[].expounding_sources[].excerpt_he`).
     - `CompassNodePopup.tsx` is a thin wrapper passing `containerEl` for absolute positioning inside `#compass-ego-graph`; all other callers leave `containerEl={null}` so the popup portals cleanly to `document.body` (`position: fixed`).
   - **Shared Dynasty Master Popup (`DynastyMasterPopup`) & `MasterNameButton`**: use `web/src/components/common/DynastyMasterPopup.tsx` and `web/src/components/common/MasterNameButton.tsx` (backed by strict alias resolution in `web/src/lib/masterLookup.ts` against `data/indexes/era_and_lineage.json`) everywhere a dynasty master or author name appears (`/topics/dynasty`, lineage triads, `CitationSlip`, `ParallelDrawerContent`, `SeferReader`, and `EntitySnippetPopup`). Unmatched names MUST render as inert plain text (never clickable buttons with fake hover styles).
   - **LIFO Transient Popup Escape Stack**: register transient popups via `pushTransientPopupPopHandler` / `unregisterTransientPopupPopHandler` in `popoverStore.ts` so `Escape` in `App.tsx` pops the topmost popup first (e.g., `EntitySnippetPopup` opened from `DynastyMasterPopup`, `DynastyMasterPopup` opened from `CitationSlip`, or `CompassNodePopup` inside Compass) without dismissing the underlying view. Ignore pointerdown clicks inside stacked sibling popup roots (`[data-entity-popup-root="1"]`, `[data-dynasty-popup-root="1"]`).
   - **Zero-Hairball Graph Layouts**: on `/topics/node`, use `computeConstellationLayout()` (`web/src/lib/constellationLayout.ts`) + `RelatedConceptsGraph.tsx` (typed angular sectors, two concentric rings, capped visible nodes with overflow chip grid, hover-only secondary peer arcs sharing the same `viaLabelHe` discourse, and balanced full-width bento/grid sections so no lopsided blank column appears).

6. **React 19, TypeScript Strictness & Text-Selection Survival**
   - Never call `setState` synchronously in `useEffect` or read/write refs during render; derive keyed tab and stack views directly during render (matching `tabStates` and `stackState` in `CitationSlip.tsx`).
   - Isolate hover, preview, popover, and selection-toolbar state inside `web/src/reader/popoverStore.ts` (`useSyncExternalStore`) so `SeferReader`, `SegmentCard`, and `SegmentMakor` never re-render on pointer hover, drawer transitions, or selection changes.
   - Zero `innerHTML` / `dangerouslySetInnerHTML` in React components (enforced by ESLint).
   - Keep pure, framework-free extraction/formatting helpers in `web/src/reader/*.ts` or `web/src/utils/*.ts` and snap Hebrew snippet windows to word boundaries (`slipHelpers.ts`).
   - Keep `subscribe` and `getSnapshot` callbacks passed to `useSyncExternalStore` module-scoped or memoized to avoid re-subscription loops.
   - Use `useEffectEvent` (React 19.2+) for non-reactive callbacks read inside Effects instead of ref workarounds, and never pass Effect Events to child components or call them during render. Consider `<Activity mode="visible" | "hidden">` when hiding tabs/drawers that should preserve state/scroll while pausing effects.

7. **Verification, Testing & Pre-Commit Workflow**
   - Add unit tests under `tests/js/*.test.ts` (run with `node --test`) for pure helpers, providing complete typed fixtures matching `web/src/types/corpus.ts` (reusing `tests/js/fixtures/sampleMaamar.ts` where appropriate).
   - **Hermetic TS Unit Tests (Zero Live `data/` Reads, ESLint-Enforced)**: Never import `node:fs` / `fs` or read `data/maamarim/**` / `data/indexes/**` from `tests/js/**/*.test.ts`, and never assert exact counts or coverage floors against live corpus shards (such as `kushyaTethers.length === 2` or `primaryQuoted >= 1700`). Put cross-language structural smoke checks against live `data/` exclusively in `tests/js/*.contract.ts` (run via `npm run test:contract` only when `schema/`, `web/src/lib/`, `web/src/reader/makorSegments.ts`, `web/src/types/corpus.ts`, or `web/citation-highlight.js` changes, and in CI `web-checks`), and rely on `scripts/validate_data.py` for data-only fixes.
   - **Keep `sampleMaamar.ts` & `corpus-smoke.contract.ts` Evolving With the Schema**: Whenever you add or modify fields in `web/src/types/corpus.ts` or `schema/*.schema.json`, introduce a new inline annotation layer (such as a new `Segment` field or `makorSegments.ts` node kind), or add a new corpus-processing feature in `web/src/lib/`, update `tests/js/fixtures/sampleMaamar.ts` (`SAMPLE_MAAMAR` / `SAMPLE_GRAPH`) with representative sample data in the same commit—always computing character offsets via `spanOf()` (never manually counting Unicode nikud codepoints)—and add a matching structural-only invariant (no exact counts/floors) to `tests/js/corpus-smoke.contract.ts`.
   - Add live-UI Playwright coverage under `tests/ui/*.spec.js` using user-facing ARIA roles, labels, visible text, URLs, and computed styles:
     - Prefer semantic Playwright locators (`getByRole`, `getByLabel`, visible text) and web-first auto-retrying assertions; never use `page.waitForTimeout()`.
     - **Derive corpus-dependent selectors dynamically**: never hardcode `?footnote=N` indices, `citation_id` strings, or Hebrew `display_ref_he` / `display_he` labels in `tests/ui/*.spec.js`. Look them up from `loadMaamar(...)` at runtime (e.g. `findIndex((c) => c.cited_via?.length > 0)`, `viaEntry.display_he`, `outerCit.citation_id`) so corpus imports or citation re-ordering cannot break E2E tests.
     - Assert **resolved** async UI states (for example `<details open>` actually displaying loaded snippet text / `<mark>`, never stopping after checking the `<details>` is open or seeing `"Loading..."`).
     - Test both Hebrew (`he`) and English (`en`) modes when changing directional icons, labels, or layout, including verifying computed CSS `transform` on directional SVGs inside `dir="ltr"` containers.
     - Test multi-slice spans (count of `.cit-active` matches total slice count) and nested slip stacking (`newBox.y < prevBox.y` plus `Escape` popping one level).
   - After any non-trivial `web/` edit, run a fresh read-only `research` subagent review using [shem-mishmuel-web-review](../shem-mishmuel-web-review/SKILL.md) paired with a `180s` conditional `schedule(..., TimerCondition=<id>)` watchdog.
   - Before every frontend/docs commit (kept separate from `data/` commits per `AGENTS.md` Rule 2), update the relevant note in `docs/engineering-fixes/` and run the full verification mirroring CI (or run `uv run python scripts/run_affected_checks.py` to select all affected suites automatically). **Never** skip unrelated Playwright specs after `web/`, `index.html`, `public/`, or shared `tests/ui/` helper edits—header, layout, i18n, and ToC changes routinely break other specs (for example `navigation-routing.spec.js`):
     ```powershell
     npm run check
     npm run test:contract   # only when schema/ or TS corpus parsers change
     npm run build
     npx playwright test     # full E2E suite matching CI web-e2e (never only edited specs)
     uv run python scripts/verify_docs.py
     ```
   - **Windows PowerShell note**: If `npm` is not on the default sandbox `PATH`, prepend the `fnm` Node 24 installation (`$env:APPDATA\fnm\node-versions\v24.16.0\installation`) for that command. On Windows, Playwright's `npx vite` `webServer` can occasionally keep stdout open after printing `ok`; pass `--reporter=list --retries=0 --timeout=20000 --workers=1` with `CI=1` and a `NotificationTimeoutSeconds` ceiling, and cancel the background task once all test lines report completion.

## Further Reference

- Two-Ink Design Language & Citation Slip architecture: [Note 64](../../../docs/engineering-fixes/64-two-ink-design-language-citation-slip-and-d1-d3-demos.md)
- React 19 migration & selection survival: [Note 44](../../../docs/engineering-fixes/44-react-typescript-migration-and-query-layer.md)
- Navigation speedups & render isolation: [Note 45](../../../docs/engineering-fixes/45-client-navigation-and-render-optimization.md)
- Live-UI Playwright suite design: [Note 21](../../../docs/engineering-fixes/21-framework-agnostic-live-ui-tests.md)
