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

2. **BiDi & Directionality Isolation (`:dir(rtl)`, Never Descendant `[dir="rtl"]`)**
   - `<html lang="he" dir="rtl">` stays `dir="rtl"` even when the UI switches to English (`data-ui-lang="en"`), while English containers set `dir="ltr"` locally.
   - **Never** write descendant CSS selectors such as `[dir="rtl"] .icon-directional` or `[dir="rtl"] .foo` to mirror chevrons, arrows, or directional layout: they match elements inside nested `dir="ltr"` subtrees and flip English `Prev`/`Next` arrows backwards (`> Prev` / `Next <`).
   - Always use the CSS `:dir(rtl)` pseudo-class (for example `.icon-directional:dir(rtl) { transform: scaleX(-1); }`) so directionality follows the element's nearest resolved `dir` ancestor.
   - Keep Hebrew source titles, citations, excerpts, and *biur* text explicitly marked `dir="rtl"` when rendered inside English `dir="ltr"` chrome, and isolate inline LTR numbers/refs cleanly.

3. **Multi-Slice Citation Spans & Full-Span Highlighting**
   - `buildAnnotatedMakorNodes()` (`web/src/reader/makorSegments.ts`) performs an atomic boundary sweep: a single citation or self-ref often emits **multiple sibling** `<a class="cit-phrase">` slices (split by nested `.rt-abbr`, `.term-gloss`, `.text-typo`, `punct_edits`, or overlapping citations where `data-cit-id` holds the innermost citation while `data-cit-ids` holds every overlapping ID).
   - **Never** add `.cit-active` or `.cit-hover` only to the clicked `anchorEl`. Always sweep every `.cit-phrase` whose `data-cit-ids` (falling back to `data-cit-id`) includes the target `citation_id`, plus matching `.cit-sup[data-cit-id=...]`, `.self-ref-link[data-selfref-id=...]`, and `.ayen-od-link[data-par-id=...]`.
   - Use `getLastLineAnchorRect()` for below-span popup anchoring so multi-line phrases position cleanly.
   - Always project raw character offsets (`char_start`, `char_end`) into `source_nikud` using `buildRawToPointedMap()` so *maqaf* (`U+05BE`) and diacritic codepoints never drift.

4. **Stacked Nested Footnotes & Progressive Citation Slip UX**
   - Keep Layer 1 of `CitationSlip.tsx` focused on source ref, `VerificationSeal`, primary external action, and excerpt; keep metadata/witnesses/expounders/parallels/In Sefer/verification in Layer-2 `role="tablist"` tabs directly above the `role="tabpanel"`.
   - When a user clicks a nested footnote link from inside an open slip (`ChainChips`, header `chainCrumb`, or `Parallels` tab), **stack** the newest slip above previous context slips inside the single `#citation-slip` wrapper instead of replacing context:
     - Check plain left-click (`button === 0 && !ctrlKey && !metaKey && !shiftKey && !altKey`) before pushing.
     - Preserve per-card tab and expanded state keyed by entry key.
     - Deduplicate cycles (pop back if the target key already exists in `parents`) and bound stack depth (`MAX_STACK_PARENTS`).
     - Give every `<aside role="dialog">` a unique `aria-labelledby` ID (`citation-slip-title` on the active card, unique IDs on context cards).
     - Keep `id="citation-slip"` on the outer stack container so outside-click dismissal ignores clicks inside any stacked card.
     - Register `popNestedSlipIfAny()` in `popoverStore.ts` so `Escape` and the top card's Close button pop one level back to context before closing the whole stack.

5. **React 19, TypeScript Strictness & Text-Selection Survival**
   - Never call `setState` synchronously in `useEffect` or read/write refs during render; derive keyed tab and stack views directly during render (matching `tabStates` and `stackState` in `CitationSlip.tsx`).
   - Isolate hover, preview, popover, and selection-toolbar state inside `web/src/reader/popoverStore.ts` (`useSyncExternalStore`) so `SeferReader`, `SegmentCard`, and `SegmentMakor` never re-render on pointer hover, drawer transitions, or selection changes.
   - Zero `innerHTML` / `dangerouslySetInnerHTML` in React components (enforced by ESLint).
   - Keep pure, framework-free extraction/formatting helpers in `web/src/reader/*.ts` or `web/src/utils/*.ts` and snap Hebrew snippet windows to word boundaries (`slipHelpers.ts`).

6. **Verification, Testing & Pre-Commit Workflow**
   - Add unit tests under `tests/js/*.test.ts` (run with `node --test`) for pure helpers, providing complete typed fixtures matching `web/src/types/corpus.ts`.
   - Add live-UI Playwright coverage under `tests/ui/*.spec.js` using user-facing ARIA roles, labels, visible text, URLs, and computed styles:
     - Assert **resolved** async UI states (for example `<details open>` actually displaying loaded snippet text / `<mark>`, never stopping after checking the `<details>` is open or seeing `"Loading..."`).
     - Test both Hebrew (`he`) and English (`en`) modes when changing directional icons, labels, or layout, including verifying computed CSS `transform` on directional SVGs inside `dir="ltr"` containers.
     - Test multi-slice spans (count of `.cit-active` matches total slice count) and nested slip stacking (`newBox.y < prevBox.y` plus `Escape` popping one level).
   - After any non-trivial `web/` edit, run a fresh read-only `research` subagent review using [shem-mishmuel-web-review](../shem-mishmuel-web-review/SKILL.md) paired with a `180s` conditional `schedule(..., TimerCondition=<id>)` watchdog.
   - Before every frontend/docs commit (kept separate from `data/` commits per `AGENTS.md` Rule 2), update the relevant note in `docs/engineering-fixes/` and verify:
     ```powershell
     npm run check
     npm run build
     npx playwright test <relevant specs>
     uv run python scripts/verify_docs.py
     ```
   - **Windows PowerShell note**: If `npm` is not on the default sandbox `PATH`, prepend the `fnm` Node 24 installation (`$env:APPDATA\fnm\node-versions\v24.16.0\installation`) for that command. On Windows, Playwright's `npx vite` `webServer` can occasionally keep stdout open after printing `ok`; pass `--reporter=list --retries=0 --timeout=20000 --workers=1` with `CI=1` and a `NotificationTimeoutSeconds` ceiling, and cancel the background task once all test lines report completion.

## Further Reference

- Two-Ink Design Language & Citation Slip architecture: [Note 64](../../../docs/engineering-fixes/64-two-ink-design-language-citation-slip-and-d1-d3-demos.md)
- React 19 migration & selection survival: [Note 44](../../../docs/engineering-fixes/44-react-typescript-migration-and-query-layer.md)
- Navigation speedups & render isolation: [Note 45](../../../docs/engineering-fixes/45-client-navigation-and-render-optimization.md)
- Live-UI Playwright suite design: [Note 21](../../../docs/engineering-fixes/21-framework-agnostic-live-ui-tests.md)
