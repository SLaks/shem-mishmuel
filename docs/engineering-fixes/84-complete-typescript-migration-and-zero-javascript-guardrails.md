# 84 — Complete TypeScript Migration (Zero JavaScript) & Multi-Layer Anti-Regression Guardrails

## Summary

Migrates all remaining `34` JavaScript files across the repository to strict TypeScript in two cleanly separated commits—first migrating all `15` runtime, demo, Service Worker, and build/lint JavaScript modules while keeping every existing unit, contract, and Playwright E2E test untouched and green (`268/268` unit, `4/4` contract, `68/68` E2E), and then migrating all `19` Playwright configuration, fixture, corpus-loader, and E2E spec files alongside six independent automated guardrails that permanently ban `.js`, `.mjs`, `.cjs`, and `.jsx` files from ever re-entering the codebase:

- **Commit 1 — Non-Test Runtime, Demo, Service Worker & Build Tooling (`15` `.js` files migrated, `7` `web/*.d.ts` sidecars retired)**: Migrates `web/{bottom-sheet,citation-highlight,mistake-store,router,search-matcher,study-store,ui-helpers}.ts`, `web/demos/{index,shared/demo-core,designs/d1-quiet-codex,designs/d2-tzuras-hadaf,designs/d3-study-desk}.ts`, `public/sw.js` -> [web/sw/sw.ts](../../web/sw/sw.ts) (isolated under [tsconfig.sw.json](../../tsconfig.sw.json) and compiled to `/sw.js` in dev and `dist/sw.js` in build by `serviceWorkerTsPlugin()` in [vite.config.ts](../../vite.config.ts)), and `vite.config.ts` + [eslint.config.ts](../../eslint.config.ts) (`--flag unstable_native_nodejs_ts_config`), with zero test modifications.
- **Commit 2 — Playwright E2E Suite & Six-Layer Zero-JavaScript Guardrails (`19` test/config `.js` files migrated)**: Migrates [playwright.config.ts](../../playwright.config.ts), [tests/ui/corpus.ts](../../tests/ui/corpus.ts), [tests/ui/fixtures.ts](../../tests/ui/fixtures.ts), and all `16` `tests/ui/*.spec.ts` files under strict `tsc` + `eslint-plugin-playwright` type-checked linting, retires the temporary Commit-1 Node `.js`->`.ts` resolver shim so `tests/js/**/*.ts` import `../../web/<module>.ts` directly under Node 24 native type stripping, and locks in permanent Zero-JS enforcement across [scripts/check-no-js.ts](../../scripts/check-no-js.ts), [eslint.config.ts](../../eslint.config.ts), [ci.yml](../../.github/workflows/ci.yml), [test_watchdog_and_codebase_guards.py](../../tests/python/test_watchdog_and_codebase_guards.py), [run_affected_checks.py](../../scripts/run_affected_checks.py), and all repository skills.

---

## Details

### 1. Problem & Residual Blind Spots After Note 44

Although [Note 40](./40-strict-typescript-unit-tests-and-type-aware-eslint.md) and [Note 44](./44-react-typescript-migration-and-query-layer.md) moved `tests/js/*.test.ts` and `web/src/**/*.{ts,tsx}` to TypeScript, `34` JavaScript files remained unchecked by `tsc` and outside `typescript-eslint` `strictTypeChecked`:

1. **Seven core browser engines (`web/*.js` + hand-maintained `web/*.d.ts` sidecars)**: `bottom-sheet.js`, `citation-highlight.js`, `mistake-store.js`, `router.js`, `search-matcher.js`, `study-store.js`, and `ui-helpers.js` were excluded from `eslint.config.js` via `globalIgnores`, allowing implementation types and `.d.ts` sidecars to drift silently.
2. **Five Two-Ink design prototype modules (`web/demos/**/*.js`)** and **the offline PWA Service Worker (`public/sw.js`)**: Untyped DOM and `ServiceWorkerGlobalScope` event handlers ran without compile-time checking or DOM-vs-WebWorker global isolation.
3. **Root build & lint configs (`vite.config.js`, `eslint.config.js`)**: Relied on `allowJs` / `checkJs` exceptions.
4. **Nineteen Playwright E2E files (`playwright.config.js`, `tests/ui/corpus.js`, `tests/ui/fixtures.js`, and `16` `tests/ui/*.spec.js` suites)**: Listed in `globalIgnores`, hiding optional-chain assumptions, untyped `page.evaluate(...)` payloads, and schema changes in `data/` shards until runtime E2E execution.

### 2. Commit 1: Runtime, Demo, Service Worker & Build Migration (Zero Test Edits)

- **Direct Strict `.ts` Engines (`web/*.ts`)**: Merged each `web/*.d.ts` declaration sidecar directly into its implementation (`bottom-sheet.ts`, `citation-highlight.ts`, `mistake-store.ts`, `router.ts`, `search-matcher.ts`, `study-store.ts`, `ui-helpers.ts`) under every strict compiler flag (`strict`, `exactOptionalPropertyTypes`, `noUncheckedIndexedAccess`, `noPropertyAccessFromIndexSignature`, `erasableSyntaxOnly`, `verbatimModuleSyntax`, `skipLibCheck: false`) and ESLint `strictTypeChecked` + `stylisticTypeChecked` + `shem-mishmuel/dom-safety` (banning `innerHTML` and `outerHTML` across all of `web/`).
- **Two-Ink Prototype Modules (`web/demos/**/*.ts`)**: Migrated `web/demos/index.ts`, `web/demos/shared/demo-core.ts`, and `web/demos/designs/{d1-quiet-codex,d2-tzuras-hadaf,d3-study-desk}.ts` (updating the four `web/demos/**/*.html` `<script type="module">` tags) with typed corpus shard interfaces and zero `innerHTML`.
- **Isolated WebWorker Compilation (`web/sw/sw.ts`, [tsconfig.sw.json](../../tsconfig.sw.json), [vite.config.ts](../../vite.config.ts))**: Moved `public/sw.js` to `web/sw/sw.ts` checked by a dedicated `tsconfig.sw.json` (`lib: ["es2024", "webworker"]`, excluded from DOM `tsconfig.json` and `tsconfig.web.json` so `window`/`document` globals cannot leak into worker code). Added `serviceWorkerTsPlugin()` in `vite.config.ts` using Vite's built-in `transformWithEsbuild` (`format: "iife"`, `target: "es2022"`) to serve `/sw.js` dynamically in dev and emit `dist/sw.js` in `generateBundle` during production builds.
- **Native TypeScript Tooling Configs ([vite.config.ts](../../vite.config.ts), [eslint.config.ts](../../eslint.config.ts), [tsconfig.node.json](../../tsconfig.node.json))**: Migrated Vite and ESLint configs to strict TypeScript (using ESLint 10's `--flag unstable_native_nodejs_ts_config` and typed third-party plugin declarations in [web/eslint-plugins.d.ts](../../web/eslint-plugins.d.ts)). Verified that all `268` unit tests, `4` contract tests, and `68` Playwright E2E tests passed with zero edits to `tests/**` or `playwright.config.js`.

### 3. Commit 2: Playwright E2E Migration & Four-Project TypeScript Topology

- **Typed Corpus & Browser Fixtures ([playwright.config.ts](../../playwright.config.ts), [tests/ui/corpus.ts](../../tests/ui/corpus.ts), [tests/ui/fixtures.ts](../../tests/ui/fixtures.ts))**:
  - Typed `corpus.ts` directly against [web/src/types/corpus.ts](../../web/src/types/corpus.ts) (`Manifest`, `TocDocument`, `TocEntry`, `Maamar`, `Citation`, `ThemesDocument`, `TopicsDocument`, `SourcesDocument`, `GraphDocument`, `AuditEntry`, `UnresolvedEntry`) so any future schema change type-checks E2E corpus helpers at `npm run typecheck` time.
  - Typed `fixtures.ts` (`WaitForReaderReadyOptions`, `SelectSubstringResult`, `SwipeDownOptions`, `assertDefined<T>()`, and typed CDP `Input.dispatchTouchEvent` calls) and all `16` `tests/ui/*.spec.ts` files (`68` E2E tests) under `tsconfig.json` and `eslint-plugin-playwright` (`flat/recommended`) with `--max-warnings=0`.
- **Direct `.ts` Unit-Test Imports**: Updated `tests/js/**/*.ts` to import `../../web/<module>.ts` directly (`allowImportingTsExtensions: true` + `noEmit: true`) under Node 24 native type stripping, retiring the temporary Commit-1 module-Load hook (`scripts/node-ts-resolver.ts`).
- **Four Non-Overlapping `noEmit: true` TypeScript Projects (`npm run typecheck`)**:
  1. [tsconfig.json](../../tsconfig.json) — Node `nodenext` + DOM types for `tests/js/**/*.ts`, `tests/ui/**/*.ts`, `web/*.ts`, `web/eslint-plugins.d.ts`, and `scripts/*.ts` (`exclude: ["web/sw/**/*.ts"]`).
  2. [tsconfig.node.json](../../tsconfig.node.json) — Root Node tool configs (`eslint.config.ts`, `vite.config.ts`, `playwright.config.ts`).
  3. [tsconfig.web.json](../../tsconfig.web.json) — Browser + React 19 bundler config for `web/src/**/*.{ts,tsx}`, `web/*.ts`, and `web/demos/**/*.ts` (`exclude: ["web/sw/**/*.ts"]`).
  4. [tsconfig.sw.json](../../tsconfig.sw.json) — Isolated `WebWorker` environment for `web/sw/**/*.ts`.

### 4. Six Permanent Zero-JavaScript Guardrails

To guarantee that no new JavaScript file or `allowJs` escape hatch ever appears in future commits or subagent runs, six independent enforcement layers were wired into local workflows, reviews, and CI:

1. **Dedicated Repo & `tsconfig` Scanner ([scripts/check-no-js.ts](../../scripts/check-no-js.ts), `npm run check:no-js`)**: Walks both the working tree (including `public/`, `web/`, `tests/`, `scripts/`, and root files) and `git ls-files` (tracked + untracked non-ignored files), failing immediately if any `.js`, `.mjs`, `.cjs`, or `.jsx` file exists or if any `tsconfig*.json` enables `allowJs`, `checkJs`, or `noEmit: false`. Prepended directly to `npm run check` in [package.json](../../package.json).
2. **ESLint AST Ban ([eslint.config.ts](../../eslint.config.ts))**: Adds `shem-mishmuel/ban-javascript-files` targeting `**/*.{js,mjs,cjs,jsx}` (with `public/**` un-ignored so static directories are scanned too), reporting an immediate error on any JavaScript `Program` node.
3. **GitHub Actions CI Gate ([.github/workflows/ci.yml](../../.github/workflows/ci.yml))**: Runs `Enforce zero JavaScript files (TypeScript-only policy)` (`npm run check:no-js`) as the first gate of `web-checks` ahead of `npm run typecheck`, `npm run lint`, `npm run test:unit`, `npm run test:contract`, `npm run build`, and 2-shard `web-e2e`.
4. **Python Codebase Guard Suite ([tests/python/test_watchdog_and_codebase_guards.py](../../tests/python/test_watchdog_and_codebase_guards.py))**: `test_zero_javascript_files_and_strict_tsconfig_no_emit` enforces zero `.js`/`.mjs`/`.cjs`/`.jsx` files across the repo, verifies `noEmit: true` and zero `allowJs`/`checkJs` across all `tsconfig*.json` files, and checks that `scripts/check-no-js.ts`, `package.json`, `.github/workflows/ci.yml`, and `eslint.config.ts` keep all Zero-JS gates wired—catching violations even during Python-only `pytest` / `unittest -O` runs.
5. **Change-Aware Check Runner Escalation ([scripts/run_affected_checks.py](../../scripts/run_affected_checks.py), [test_run_affected_checks.py](../../tests/python/test_run_affected_checks.py))**: `_is_forbidden_js_file()` escalates any changed or untracked `.js`/`.mjs`/`.cjs`/`.jsx` path directly to `npm run check` (triggering `check:no-js` failure), and routes `tests/ui/*.spec.ts`, `tests/ui/{corpus,fixtures}.ts`, and `playwright.config.ts` cleanly.
6. **Blocking Reviewer & Developer Skill Rules ([shem-mishmuel-web-review](../../.agents/skills/shem-mishmuel-web-review/SKILL.md), [shem-mishmuel-web-dev](../../.agents/skills/shem-mishmuel-web-dev/SKILL.md), [shem-mishmuel-deep-code-review](../../.agents/skills/shem-mishmuel-deep-code-review/SKILL.md), [AGENTS.md](../../AGENTS.md))**: Adds **Rubric Item 0 (`BLOCKING`)** to `shem-mishmuel-web-review` so every frontend code-review subagent blocks any `.js`/`.mjs`/`.cjs`/`.jsx` file, `allowJs`/`checkJs`, `@ts-ignore`/`@ts-nocheck`, or guardrail weakening.

### 5. Verification

- `git ls-files '*.js' '*.mjs' '*.cjs' '*.jsx'`: `0` files across the entire repository.
- `npm run check`: `check:no-js` (`0` violations) + 4-project `tsc` (`0` errors) + `eslint --max-warnings=0 .` (`0` errors, `0` warnings) + `268/268` unit tests (`64` suites).
- `npm run test:contract`: `4/4` live-corpus structural contract smoke tests passed (including 1-for-1 Python/TypeScript `tokenizeClientQuery` parity).
- `npm run build`: clean production bundle (`dist/sw.js`, `dist/404.html`, main reader + `4` Two-Ink demo entrypoints).
- `npx playwright test`: `68/68` migrated `.spec.ts` live-UI E2E tests passed.
- `uv run ruff format --check`, `uv run ruff check`, `uv run ty check` (`linux` & `win32`), `uv run pytest -n auto`, `uv run python -O -m unittest discover -s tests/python`, and `uv run python scripts/verify_docs.py`: all passed with `0` errors.
