# 41 — Full-Coverage Zero-DOM UI Unit Tests, Router/Bottom-Sheet Race Fixes & `ui-helpers.js` Extraction

## Summary

Extends `tests/js/` from 3 suites / 14 tests to 7 suites / 168 tests so every zero-DOM UI module is unit-tested, including corner cases and race conditions. New suites cover the path router ([router.test.ts](../../tests/js/router.test.ts)), the study tracker ([study-store.test.ts](../../tests/js/study-store.test.ts)), the mobile swipe-to-dismiss sheet ([bottom-sheet.test.ts](../../tests/js/bottom-sheet.test.ts)), and a new pure-helper module extracted from `app.js` ([ui-helpers.js](../../web/ui-helpers.js), [ui-helpers.test.ts](../../tests/js/ui-helpers.test.ts)). The existing citation-highlight, mistake-store, and search-matcher suites gain storage-failure, corrupt-payload, boundary, and adversarial-input cases. Writing the tests surfaced and fixed six real bugs:

1. **Bottom sheet: `onDismiss` after teardown.** `destroy()` did not cancel the pending 195 ms dismiss timer.
2. **Bottom sheet: snap-back wiping a new drag.** Grabbing the sheet again during the 230 ms snap-back let the stale `resetStyles` timer clear the new drag's `transform` mid-gesture.
3. **Bottom sheet: re-grab during a committed dismiss.** A new drag could start while the exit animation was running and hijack it.
4. **Router: synchronous handler throws escaped `navigate()`.** In History API fallback mode, a handler that threw synchronously escaped `navigate()`, but async rejections were swallowed. A rejecting handler during `popstate` also surfaced as an unhandled rejection.
5. **`intToGematria` edge inputs.** Fractional input (`1.5`) spun forever in the subtraction loop, and `0` / `NaN` rendered a bare `״`.
6. **`formatOccasionLabel` leaking Hebrew into the English UI.** A label like `שנת ... שבת חנוכה` with no known year was treated as year-only, so the raw Hebrew appeared in the English UI.

A seventh fix: in `formatMistakesForPrompt`, CRLF blank lines in mistake context collapsed to two spaces instead of one.

## Details

### Coverage map

| Module | Suite | Highlights |
| --- | --- | --- |
| `web/router.js` | `router.test.ts` | `parse` / `buildUrl` / `isAppUrl` run under **both** `URLPattern` and the RegExp fallback; base-path boundary stripping; drawer precedence (`footnote > audit > parallel > selfref`); malformed percent escapes; round-trip property; History API runtime (push/replace, popstate traverse, click interception with modifier / `target` / `download` / cross-origin / `/data` exclusions, scroll-sync de-duplication, `file:` protocol); Navigation API runtime (intercept options, `focusReset` for preserve-focus sources, ignored hash/download/form events, `navigate()` throw fallback, swallowed `committed` / `finished` rejections); no-`window` SSR path. |
| `web/study-store.js` | `study-store.test.ts` | Learned / bookmarks / notes / highlights / last-read; `subIndex` `null` vs missing; 120-char snippet cap; corrupt JSON and wrong-shape payloads; `setItem` quota errors, throwing `getItem`, and a missing `localStorage`; export/import round trip and partial imports. |
| `web/bottom-sheet.js` | `bottom-sheet.test.ts` | Injected `FakeGesture` + `mock.timers`; distance / velocity thresholds (`> 16px`, `min(120, 28% height)`, `velocityY > 8`); backdrop opacity clamp; start gating (disabled, hidden, scrolled body vs handle); direction cancellation vs wobble; all timer races. |
| `web/ui-helpers.js` | `ui-helpers.test.ts` | `esc`, `intToGematria` (1–999 unique, `טו`/`טז`), `safeHttpUrl` (rejects `javascript:` / `data:` / protocol-relative), external ref prefixes, `isSourceTextUnavailable`, citation param resolution, audit-section inference, occasion labels. |
| `web/mistake-store.js` | `mistake-store.test.ts` | Storage failures, corrupt payloads, location coercion, unique ids with and without `crypto.randomUUID`, merge ordering and id collisions, backtick fencing. |
| `web/citation-highlight.js` | `citation-highlight.test.ts` | Invalid `maxLen`, float/malformed spans, touching spans, custom escapers, ellipsis de-duplication, early/late/diyuk-only focus windows. |
| `web/search-matcher.js` | `search-matcher.test.ts` | Empty queries/fields, single-string fields, HTML/nikud/maqaf/final-letter folding, gershayim, raw-offset spans that cover trailing nikud, adversarial in-bounds offsets. |

### Race-safety fixes

- **`attachBottomSheetSwipe`** now tracks `dismissTimer` and `snapBackTimer`. `panstart` is ignored while a dismiss is committed or after `destroy()`. Starting a drag clears any pending snap-back. `destroy()` is idempotent: it clears both timers, resets inline styles, and tears down the gesture, so `onDismiss` can never fire after teardown. `GestureClass` (default `TinyGesture`) is injectable so tests can drive `panstart` / `panmove` / `panend` deterministically.
- **`createRouter`** routes every History API fallback dispatch through `runFallbackRoute()`, which runs the handler inside a `new Promise` executor and always settles. Synchronous throws and async rejections are therefore treated the same way, which matches the Navigation API path where `finished` rejects. Because the executor runs synchronously, the ordering is unchanged. "Last navigation wins" stays enforced by aborting the previous handler's `AbortSignal`. The tests resolve two handlers out of order and assert that only the newest one commits.

### `ui-helpers.js` extraction

`app.js` is a ~8,300-line DOM-bound module with shared module state, so it cannot be imported under Node. Its pure helpers (`esc`, `intToGematria`, `safeHttpUrl`, `stripExtPrefix`, `formatRefUi`, `isSourceTextUnavailable`, `setsEqual`, `getNumberedCitations`, `resolveCitationParam`, `inferAuditSectionFromId`, and the occasion translator as `formatOccasionLabel(labelHe, yearNum, yearHe, lang)`) now live in `web/ui-helpers.js` with a `.d.ts` sidecar. `app.js` imports them and keeps a thin `formatOccasionUi` wrapper that passes `state.uiLang`. DOM-bound rendering and view orchestration in `app.js` remain covered by the Playwright suites in `tests/ui/` (see [21](./21-framework-agnostic-live-ui-tests.md)).

### Test patterns

- Browser globals (`window`, `document`, `localStorage`, `crypto`, `URLPattern`) are installed with `Object.defineProperty(globalThis, ..., { configurable: true })` and removed or restored in `afterEach` / `finally`. Fakes are structural because the tsconfig omits the DOM lib.
- `assert.equal` from `node:assert/strict` is an assertion signature (`asserts actual is T`), so after `assert.equal(arr[0]?.x, v)` TypeScript narrows `arr[0]`. Later accesses therefore use `.` rather than `?.` to satisfy `no-unnecessary-condition`.
- Timer-driven code uses `mock.timers.enable({ apis: ["setTimeout"] })` and `mock.timers.tick(ms)` to step precisely across the 195 ms and 230 ms animation boundaries.
