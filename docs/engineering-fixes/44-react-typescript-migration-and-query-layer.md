# 44 — React 19 + Strict TypeScript UI Migration, Selection Survival & TanStack Query Layer

## Summary

Migrated the entire Shem MiShmuel web application from vanilla DOM manipulation (`web/app.js`) to **React 19** + **strict TypeScript** (`.tsx`, zero `innerHTML`/`dangerouslySetInnerHTML`) over a zero-regression 7-commit strangler-fig rollout, preserving every user-facing behavior across all 49 core Playwright E2E tests (`12` specs) and `168+` Node unit tests:

- **Strict React + TypeScript Build & Lint Guardrails**: Separate strict [tsconfig.web.json](../../tsconfig.web.json) (`strict`, `exactOptionalPropertyTypes`, `noUncheckedIndexedAccess`, `noPropertyAccessFromIndexSignature`) and ESLint 10 type-checked React hooks/no-HTML rules (`eslint --max-warnings=0 .`) guaranteeing declarative JSX rendering with zero raw HTML string interpolation.
- **5-Layer `SegmentMakor` Text-Selection Survival Invariant**: Keeps live DOM `Text` nodes and browser `Range` selections completely stable across annotation hovers, bookmark toggles, theme cycles, drawer open/close transitions, and scroll-spy via `React.memo` on `SegmentMakor`, deterministic `<Fragment>` text runs from `buildAnnotatedMakorNodes`, externalized hover/selection state in [popoverStore.ts](../../web/src/reader/popoverStore.ts) (`useSyncExternalStore`), and class-based DOM hover highlighting (verified by [selection-stability.spec.js](../../tests/ui/selection-stability.spec.js)).
- **Shared `@tanstack/react-query` Data & Prefetch Layer**: Consolidates `import.meta.glob("/data/**/*.json")` loading, persistent infinite-stale corpus/shard caching, and concurrent in-flight deduplication into [queries.ts](../../web/src/data/queries.ts), wrapped by `<QueryClientProvider>` in [main.tsx](../../web/src/main.tsx) and consumed across `App.tsx`, `SearchModal.tsx`, `StudyHubModal.tsx`, and `SelfRefDrawerContent.tsx`.
- **Clean Router Hook Wrapper Over Native Navigation API Engine**: Extracts router lifecycle, legacy `#maamar_id` canonicalization, debounced search URL sync, and synchronous `scroll-sync` fast-path updates into [useAppRouter.ts](../../web/src/hooks/useAppRouter.ts), retaining [router.js](../../web/router.js) after evaluating `react-router` (which would reimplement Navigation API + `URLPattern` matching, break existing unit tests, and lose synchronous scroll-sync fast paths).
- **Scoped CSS Modules Extraction**: Moves self-contained overlay/popover component CSS out of [styles.css](../../web/styles.css) into component-colocated Vite CSS Modules (`ToastBanner.module.css`, `DisplayPrefsPopover.module.css`, `InlinePopover.module.css`, `SelectionToolbar.module.css`) while keeping global theme tokens, shared `.prefs-opt-btn` pill utilities, `.hidden`, reader typography, and `@media print` intact.

---

## Details

### 1. Seven-Commit Strangler-Fig Architecture

1. **Tooling & Type Contracts**: Installed React 19 + `@vitejs/plugin-react`, added [tsconfig.web.json](../../tsconfig.web.json), typed sidecar `.d.ts` files for existing vanilla JS stores (`web/router.d.ts`, `web/study-store.d.ts`, `web/mistake-store.d.ts`, `web/bottom-sheet.d.ts`, `web/ui-helpers.d.ts`), and added strict ESLint enforcement disallowing `innerHTML` / `dangerouslySetInnerHTML` in `web/src/`.
2. **State Bridge & Typed Helpers**: Added `web/src/types/corpus.ts`, `web/src/i18n/strings.ts`, `web/src/utils/format.ts`, `web/src/components/common/HighlightedExcerpt.tsx`, and `web/src/state/appBridge.ts` (`useSyncExternalStore` selector store with shallow field subscription).
3. **Overlay Popovers, Banner, Modals & Drawers**: Ported `ToastBanner`, `DisplayPrefsPopover`, `MistakeModal`, `StudyHubModal`, `SearchModal`, `PrintModal`, `ShortcutsModal`, `ProvenanceModal`, and `Citation`/`Audit`/`Parallel`/`SelfRef`/`Unavailable` drawer components cleanly in `.tsx`.
4. **Navigation Shell & Secondary Index Views**: Migrated `TopBar`, multi-axis `TocSidebar`, `TopicsView` (6 tabs including graphs, bridges, *meshalim*, lineages, and collective motifs), `SourcesView`, and `ThemesView`.
5. **Full Sefer Reader Takeover (`13f496b`)**: Added `SegmentMakor`, `SegmentNotes`, `SegmentCard`, `StudyControlsBar`, `MiniOutline`, `InlinePopover`, `SelectionToolbar`, `SeferReader`, and root `<App />` (`index.html` -> `web/src/main.tsx`), retiring `web/app.js` and temporary strangler island mount scripts.
6. **TanStack Query, Router Hook & CSS Modules Cleanup**: Replaced duplicate per-module caches with `@tanstack/react-query`, extracted `useAppRouter.ts`, and extracted colocated `.module.css` files.

### 2. Why `SegmentMakor` Preserves Browser Selection Ranges

Mutating text-run DOM nodes during hover or UI transitions destroys active `window.getSelection()` ranges. Five cooperating boundaries prevent that:

1. `SegmentMakor` is wrapped in `React.memo`, depending solely on point-in-time textual props (`text`, citations, `rashei_tevos`, `glosses`, `typos`, `punctEdits`, `highlights`, `notes`, `showNikud`, `showPunct`, `inlineRt`, `inlineTypos`, `showHighlightSpans`).
2. `buildAnnotatedMakorNodes()` produces deterministic key sequences so unchanged segments keep identical React child keys and `Text` DOM nodes.
3. Hover previews, `#rt-popover` tooltips, and `#selection-toolbar` state live in external [popoverStore.ts](../../web/src/reader/popoverStore.ts) (`useSyncExternalStore`), completely outside `<SeferReader>` / `<SegmentCard>` state.
4. `SeferReader` toggles `.cit-hover` / `.gloss-hover` CSS classes directly on `sheetRef.current` rather than passing hovered IDs down as React props to every segment.
5. Annotation link URLs include `revealed: revealedKey` only on explicit *Kinyan* reveals, preserving URL round-tripping across study modes without invalidating `SegmentMakor` during reading interactions.

### 3. Data Caching (`@tanstack/react-query`) & Router Choice

- **`web/src/data/queries.ts`**: Configures a single `queryClient` with `staleTime: Infinity` and `gcTime: Infinity` (static build-time JSON corpus shards never go stale within a session) and routes `manifest`, `toc`, `topics`, `sources`, `themes`, `graph`, `collective_motifs`, `unresolved_sources`, audit shards, and per-maamar JSON modules through `queryClient.query(...)`. Concurrent callers in `App.tsx`, `SearchModal.tsx` (12-worker corpus indexing), `TopicsView.tsx`, `StudyHubModal.tsx` (offline precaching), and `SelfRefDrawerContent.tsx` (`useQuery`) share one cache and in-flight promise table.
- **Router Evaluation (`web/router.js` + `web/src/hooks/useAppRouter.ts`)**: `react-router` was evaluated and intentionally rejected because [web/router.js](../../web/router.js) already implements native Navigation API (`window.navigation`) + `URLPattern` (with History + RegExp fallback), legacy `#maamar_id` canonicalization, multi-axis query/path encoding, and synchronous `scroll-sync` / `search-input` `replaceState` fast paths backed by Playwright and `tests/js/` tests. Extracting `useAppRouter()` keeps React lifecycle clean without risking routing regressions.

### 4. Structured Highlight Runs & Helper Deduplication

- **HTML-Free Citation Highlight Runs**: Replaced HTML-string builders (`highlightCitationExcerpt`, HTML `buildCenteredExcerptPreview`, and `EscapeFn`) in the typed API ([citation-highlight.d.ts](../../web/citation-highlight.d.ts)) with structured `buildExcerptHighlightRuns()` and `buildCenteredExcerptPreviewRuns()` in [citation-highlight.js](../../web/citation-highlight.js), consumed directly by `<HighlightedExcerpt />` ([HighlightedExcerpt.tsx](../../web/src/components/common/HighlightedExcerpt.tsx)) and tested on `ExcerptHighlightRun[]` in [citation-highlight.test.ts](../../tests/js/citation-highlight.test.ts) (with thin un-typed adapters in `citation-highlight.js` only for the `demos.html` Vite build entry).
- **Dead Helper Removal & Single Source of Truth**: Removed unused legacy helpers (`esc`, `setsEqual`) from [ui-helpers.js](../../web/ui-helpers.js) / [ui-helpers.d.ts](../../web/ui-helpers.d.ts), re-exported shared helpers (`EXTERNAL_REF_PREFIXES`, `intToGematria`, `safeHttpUrl`, `stripExtPrefix`, `isSourceTextUnavailable`) from [format.ts](../../web/src/utils/format.ts) to eliminate duplication, and updated [ui-helpers.test.ts](../../tests/js/ui-helpers.test.ts) to test `stripNikudStr` and `cssEscapeId`.
