---
name: shem-mishmuel-web-review
description: Lightweight fresh-subagent code reviewer for frontend and TypeScript changes under `web/`, `index.html`, `scripts/*.ts`, `tests/js/`, `tests/ui/`, and root TypeScript/build configs. Audits diffs for Zero-JavaScript policy violations, strict TypeScript hygiene, TanStack Query self-deadlocks, BiDi/RTL CSS descendant-selector mirroring bugs, partial multi-slice citation highlighting, stacked nested slip regressions, selection-stability breaks, React 19 hook/render hygiene, XSS/URL safety, lazy-loading UX, and Playwright test strength. Invoke in a fresh read-only `research` subagent after any non-trivial frontend edit.
---

# Shem MiShmuel Web Code Review Checklist

Run this review in a **fresh read-only `research` subagent** (`invoke_subagent`) after every non-trivial edit under `web/`, `index.html`, `scripts/*.ts`, `tests/js/`, `tests/ui/`, or root TS/Vite/ESLint/Playwright configs before final verification and commit. Inspect the actual diff (`git --no-pager diff <base>..HEAD` or unstaged `git --no-pager diff` plus newly added files).

## Invocation & Anti-Hang Protocol

1. **Coordinator Watchdog (Mandatory)**: Immediately pair the `invoke_subagent` review call with a one-shot conditional timer `schedule(DurationSeconds=180, TimerCondition=<reviewer_conversation_id>, Prompt="Watchdog: check Web Reviewer progress")`. If it fires, run `manage_subagents(Action="list")` + `manage_task(Action="list")`, `kill` any stuck reviewer, and respawn cleanly.
2. **Reviewer Anti-Hang Rules (Include in Every Review Prompt)**:
   - Always pass `git --no-pager diff` (never bare `git diff`).
   - Always pass `WaitMsBeforeAsync: 10000` and `NotificationTimeoutSeconds: 60` on shell commands.
   - Never spawn nested subagents or background commands; complete directly and send the review via `send_message`.

## Review Rubric (Check Every Applicable Item)

0. **Zero-JavaScript & Strict TypeScript Policy (BLOCKING)**
   - **BLOCK** any new or reintroduced `.js`, `.mjs`, `.cjs`, or `.jsx` file anywhere in the repository (`web/`, `public/`, `tests/js/`, `tests/ui/`, `scripts/`, or root configs). Every browser module, Service Worker (`web/sw/sw.ts`), prototype demo (`web/demos/**/*.ts`), Node script (`scripts/*.ts`), unit/contract test (`tests/js/**/*.ts`), Playwright E2E spec/fixture (`tests/ui/**/*.ts`, `playwright.config.ts`), and build/lint config (`vite.config.ts`, `eslint.config.ts`) MUST be strict TypeScript (`.ts` or `.tsx`).
   - **BLOCK** enabling `allowJs: true`, `checkJs: true`, or `noEmit: false` in any `tsconfig*.json` (`tsconfig.json`, `tsconfig.node.json`, `tsconfig.web.json`, `tsconfig.sw.json`), or weakening `scripts/check-no-js.ts`, `shem-mishmuel/ban-javascript-files` in `eslint.config.ts`, `.github/workflows/ci.yml` (`npm run check:no-js`), or `test_zero_javascript_files_and_strict_tsconfig_no_emit` in `tests/python/test_watchdog_and_codebase_guards.py`.
   - **BLOCK** `@ts-ignore`, `@ts-nocheck`, unjustified `@ts-expect-error`, untyped `any` escape hatches, or non-erasable TypeScript constructs (`enum`, `namespace`, parameter properties) that break `erasableSyntaxOnly: true` and Node native type stripping.

1. **TanStack Query, Build-Time URL Hash Registry & Async Loading Safety (BLOCKING)**
   - BLOCK any `useQuery({ queryKey: X, queryFn })` that calls `fetchMaamar(...)` or any wrapper invoking `queryClient.query({ queryKey: X, ... })` with the same `queryKey` (causes permanent self-deadlock stuck in loading state). Require raw `loadData<T>(path)` inside `queryFn`.
   - **BLOCK** any direct `fetch(...)`, `window.fetch(...)`, `globalThis.fetch(...)`, or `(globalThis as ...).fetch` call anywhere in `web/` outside `web/hashed-fetch.ts` and `web/sw/sw.ts`, or any weakening of `smFetchGuard/no-raw-fetch` in `eslint.config.ts` / `assertUrlHashMapMatchesRegistry()` in `web/hashed-url-registry.ts`.
   - **BLOCK** any `fetch()`ed URL, `public/` static file, `<link href="/...">` in `index.html`, `site.webmanifest` icon, or Service Worker registration URL that is not registered in `web/hashed-url-registry.ts`, lacks a build-time `?v=<sha256_8>` hash embedded in `<script id="sm-url-hashes" type="application/json">` inside `index.html` (`and dist/404.html`) and resolved via `hashedFetch()` / `resolveHashedUrl()`, or introduces a URL mismatch between `<link rel="preload" href="/fonts/SBL_Hbrw.ttf?v=...">` and CSS `@font-face`.
   - **BLOCK** any `web/sw/sw.ts` change that serves unversioned (`url.search === ""`, non-`/assets/`) requests cache-first instead of network-first, or any `externalOriginFetch()` change allowing non-HTTPS or same-origin URLs.
   - Verify secondary/target shard fetches inside list rows or `<details>` panels are gated by `enabled: isOpen && ...` so expanding slips or rendering tabs does not trigger eager N+1 shard storms.
   - **BLOCK** any `import.meta.glob` targeting `/data/**`, any frontend reference to monolithic `data/indexes/sources.json` (require `sources_manifest.json` + `resolveSourceShardForRef` / `sourcesShardQueryOptions`), any offline-caching loop that hydrates full corpus JSON into `queryClient` heap instead of streaming into `CacheStorage` (`streamPathsToOfflineCache`), or any increase/bypass of `DIST_ASSETS_HARD_LIMIT_BYTES` (`5 MB`) or `DIST_INDEX_HTML_GZIP_HARD_LIMIT_BYTES` (`65 KB`) in `scripts/build-corpus-static.ts`.
   - Flag any `queryClient.getQueryData()` read inside a render body (non-reactive); require `useQuery` + `select` or restricting `getQueryData` to imperative callbacks.
   - Verify Playwright tests assert **resolved** content (not just `<details[open]>` or loading placeholders).

2. **BiDi, RTL/LTR Chrome, Directional Arrows & CSS (BLOCKING)**
   - BLOCK any new descendant CSS selector of the form `[dir="rtl"] .some-class` or `[dir="ltr"] .some-class` used for mirroring icons, arrows, or directional borders, because `<html dir="rtl">` remains set in English mode (`data-ui-lang="en"`). Require `:dir(rtl)` / `:dir(ltr)`.
   - BLOCK any hardcoded directional arrow glyph (`←`, `→`) in JSX/TSX that is not branched on `uiLang`/`dir`, any ASCII arrow (`->`, `<-`) in user-facing UI, and any hardcoded `dir="rtl"` on horizontal flow containers (such as lineage triads or shortest-path bridges) that invert reading direction in English mode. Require `<ArrowEndIcon />` (`.icon-directional:dir(rtl)`) or explicit `uiLang === "en" ? "→" : "←"`.
   - Flag spatial-anchor icons (panels/drawers pinned to a fixed physical viewport side under `<html dir="rtl">`, such as `CollapsePanelIcon`, `StudyDeskIcon`, and `TocIcon`) that wrongly carry `.icon-directional` and flip backwards in English `dir="ltr"` containers, and verify collapsed chevrons handle both `:dir(rtl)` and LTR.
   - Verify Hebrew corpus refs, excerpts, and *biur* blocks carry explicit `dir="rtl"` inside English UI chrome, and interactive English controls inside RTL pages carry `dir={dir}` (`getUiDir(uiLang)`).
   - Prefer logical properties (`*-inline-start`, `*-inline-end`, `text-align: start`) over new physical `left`/`right` layout properties; flag mixed-direction dynamic text missing `dir="auto"` / `<bdi>` or explicit `dir`.

3. **Interactive Affordances & User-Facing Label Hygiene (BLOCKING)**
   - BLOCK any `cursor: pointer` (or hover highlight/border/underline) declared on a base CSS class that is also applied to non-clickable elements (`<div>`, `<span>`, `<section>` without `onClick` / `role="button"` / `href`), such as static cards in `ThemesView` or stats rows in `ProvenanceModal`. Require scoping `cursor: pointer` and `:hover` rules strictly to interactive elements (`a.cls`, `button.cls`, `.cls[role="button"]`, `.cls[data-cit-id]`).
   - BLOCK any user-facing rendering of raw lowercase internal slug IDs (`occ.parsha_id`, `section_id`, `maamar_id` like `"vayeshev"`, or `cy-...` in search inputs), any English transliteration of Parsha/Moed titles, any numeric `5670..5686` display of *Shem MiShmuel* Hebrew years (require `sectionTitleUi()`, `yearDisplayUi()`, and `formatNumericHebrewYear()` keeping Parsha/Moed names and `עת״ר..תרפ״ו` years in Hebrew in both `he` and `en`), and any hardcoded `dict.openInSefaria` label on non-Sefaria provider URLs (require `openExternalSourceLabelUi()`).
   - Verify clickable filter tags/chips use semantic `<button type="button">` with `aria-pressed` (not clickable `<span>` or inert badges).
   - BLOCK any `scrollIntoView` / `window.scrollTo` / `window.scrollBy` triggered on hover (`onMouseEnter` / `onPointerEnter` / `onMouseOver`); hover must only highlight.
   - Flag any identical heading rendered directly below an expansion toggle (`CollapsibleTopicSection` / `<summary>`) showing the same text.
   - **BLOCK** any new or modified viewport-level `position: sticky` header/bar pinned to `top: var(--topbar-h, ...)` that floats detached when `.top-bar.is-scroll-hidden` hides the main header. Require either normal document flow (preferred for tall/mid-page bars like `.topics-filter-bar` so they never jump over hero headings or consume scroll-up height) or a paired `.top-bar.is-scroll-hidden ~ .workspace .<bar>` slide-away rule (`transform: translateY(calc(-1 * (var(--topbar-h, 48px) + <offset> + 100%)))`, `pointer-events: none`, matching `0.22s var(--ease-out)` transition, and `prefers-reduced-motion: reduce`) for slim top-of-workspace bars already stuck before `scrollY = 80px` (only `<= 4px` indicators like `#reading-progress-bar` may dock at `top: 0`). Exempt internal scroll-container sticky headers (`.toc-section-header` / `.toc-year-toggle` inside `#toc-tree`) and full-height side columns (`.toc-sidebar`, `.source-drawer`, `.sliding-pane-stack`, `.river-svg-scroll`).

4. **Citation Span Highlighting & Offset Projection (BLOCKING)**
   - Verify active/hover highlighting sweeps **every** sibling `.cit-phrase` slice matching `data-cit-ids` (fallback `data-cit-id`), plus matching `.cit-sup`, `.self-ref-link`, and `.ayen-od-link` — never only a single clicked `anchorEl`.
   - Verify any raw-to-nikud offset slicing uses `buildRawToPointedMap()` (preserving *maqaf* `U+05BE`) and snaps snippet windows to word boundaries without chopping Hebrew words.

5. **Stacked Nested Slips, Shared Entity/Dynasty Popups, Focus, A11y & Keyboard Flow**
   - Verify links opening nested footnotes inside `CitationSlip` check plain left-click (`button === 0 && !ctrlKey && !metaKey && !shiftKey && !altKey`), preserve per-card tab state, deduplicate cycles, cap stack depth, and render the newest slip above previous context slips inside `#citation-slip`.
   - Verify every `<aside role="dialog">` has a unique `aria-labelledby` ID, `Close` / `Escape` pops one nested level before closing the stack (`popNestedSlipIfAny()`), and outside-click dismissal ignores clicks on every card in the stack.
   - Verify new source or *maamar* chips reuse the shared `EntitySnippetPopup` (`chipPopupHandlers.ts` + `entityPopupStore.ts`) rather than introducing duplicate popups, preserve `href` for non-plain clicks, and lazily gate `sourcesIndexQueryOptions()` / `maamarQueryOptions()`.
   - Verify master/author name buttons use `MasterNameButton` + `masterLookup.ts` (`era_and_lineage.json`), opening `DynastyMasterPopup` only on true matches (inert text otherwise, zero false positives on unrelated scholars sharing a city/title), and register with `pushTransientPopupPopHandler` so LIFO `Escape` and cross-popup outside-click guards work cleanly.
   - Verify graph visualizations (`RelatedConceptsGraph` / `computeConstellationLayout`) cap visible nodes, group spokes without all-to-all hairballs, keep hover-only secondary arcs non-scrolling, and provide a responsive mobile list fallback.
   - Verify no `tabIndex`, `aria-expanded`, `aria-controls`, or `aria-selected` regressions break WAI-ARIA navigation.

6. **React 19 Hygiene, Selection Stability & Security**
   - No `setState` synchronously inside `useEffect` and no ref reads/writes during render.
   - No hover/preview/popover/selection state lifted into `SeferReader`, `SegmentCard`, or `SegmentMakor` (must stay in `popoverStore.ts`).
   - Verify `useSyncExternalStore` `subscribe`/`getSnapshot` references are stable (module-scoped or memoized), and any `useEffectEvent` is never passed to children or called during render.
   - Zero `innerHTML` / `outerHTML` / `dangerouslySetInnerHTML` across `web/`, and every external URL passes through `safeHttpUrl()`.
   - CSS changes use semantic Two-Ink tokens (`--paper-*`, `--ink-*`, `--rule-*`, `--slate`, `--rubric`, `--seal`, `--btn-*`) with readable contrast across Light, Sepia, and Dark themes.

7. **Tests, Docs & Commit Hygiene**
   - Pure helpers in `web/*.ts`, `web/src/reader/*.ts`, or `web/src/utils/*.ts` have offline `node --test` coverage in `tests/js/*.test.ts`.
   - BLOCK any `node:fs` / `fs` import or live `data/` read inside `tests/js/**/*.test.ts` (enforced by ESLint), and flag exact live-corpus counts or floors (`kushyaTethers.length === 2`, `>= 1700`) even inside `tests/js/*.contract.ts` (contract tests may assert structural invariants only).
   - Flag changes to `web/src/types/corpus.ts`, `web/src/lib/`, or `web/src/reader/makorSegments.ts` that introduce new schema fields, annotation layers, or corpus features without updating `tests/js/fixtures/sampleMaamar.ts` (using `spanOf()` for all offsets, never manual codepoint counts) and adding any corresponding structural invariant to `tests/js/corpus-smoke.contract.ts` (using `runVenvPython` against the real `smlib.*` / Pydantic v2 implementation rather than AST or stdlib-only re-implementations).
   - Non-trivial UI fixes/features have live-UI Playwright assertions in `tests/ui/*.spec.ts` covering both happy path and edge cases (EN mode, multi-slice spans, nested stacking, async resolution).
   - **Full E2E Before Commit (BLOCKING on UI/label/layout changes)**: Whenever a diff modifies `web/`, `index.html`, `public/`, `vite.config.ts`, `playwright.config.ts`, or shared `tests/ui/` helpers (especially `TopBar.tsx`, `strings.ts`, `styles.css`, number/label formatting, or collapsed/expanded defaults), search `tests/ui/*.spec.ts` for affected accessible names/selectors (e.g. `toLocaleString("en-US")` changes breaking regexes) and confirm the author ran the **full** `npx playwright test` suite—not only the spec they edited.
   - Flag brittle CSS/XPath Playwright locators where `getByRole`/`getByLabel` applies, and block hardcoded `page.waitForTimeout()` calls.
   - **BLOCK** hardcoded `?footnote=N` indices, `citation_id` strings, or Hebrew `display_ref_he` / `display_he` labels in new or edited `tests/ui/*.spec.ts` assertions when they can be derived dynamically from `loadMaamar(...)` (prevents breakage when corpus imports re-order or add citations).
   - `docs/engineering-fixes/` updated when adding/extending a subsystem, `uv run python scripts/verify_docs.py` passes, and code/docs commits contain zero `data/` diffs.

## Required Output Format

Respond concisely using only directly observed `file:line` references from the diff or read files:

```markdown
Verdict: PASS | PASS WITH NITS | BLOCK

### Blocking Issues (must fix before commit/merge)
- [file:line] Brief description of bug, correctness gap, or invariant violation, plus concrete fix. (Write "None." if Verdict is not BLOCK.)

### Non-Blocking Nits
- [file:line] Minor cleanup, readability, or test-coverage suggestion. (Write "None." if none.)

### Scope Reviewed
- Files/commit range inspected and key invariants checked.
```
