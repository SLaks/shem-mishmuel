# 40 — Strict TypeScript JS Unit Tests, Typed Module Declarations & Type-Aware ESLint

## Summary

Ports the zero-DOM web module unit tests in `tests/js/` from plain JavaScript to strict, idiomatic TypeScript ([citation-highlight.test.ts](../../tests/js/citation-highlight.test.ts), [mistake-store.test.ts](../../tests/js/mistake-store.test.ts), [search-matcher.test.ts](../../tests/js/search-matcher.test.ts)). It adds hand-written declaration sidecars for the modules under test ([citation-highlight.d.ts](../../web/citation-highlight.d.ts), [mistake-store.d.ts](../../web/mistake-store.d.ts), [search-matcher.d.ts](../../web/search-matcher.d.ts)), a maximally strict [tsconfig.json](../../tsconfig.json) (TypeScript 6, every `strict` family flag plus `exactOptionalPropertyTypes`, `noUncheckedIndexedAccess`, `noPropertyAccessFromIndexSignature`, `erasableSyntaxOnly`, `verbatimModuleSyntax`, and `skipLibCheck: false`), and a type-aware ESLint 10 flat config ([eslint.config.js](../../eslint.config.js)) built on `typescript-eslint` `strictTypeChecked` + `stylisticTypeChecked`. Tests run directly under `node --test` through Node's native type stripping (no transpiler or bundler), and `npm run check` / [js-tests.yml](../../.github/workflows/js-tests.yml) enforce `tsc` + `eslint --max-warnings=0` + unit tests.

## Details

### Runtime: native Node type stripping

- Node `>= 22.18` strips erasable TypeScript syntax by default, so `node --test "tests/js/**/*.test.ts"` runs the suites with zero build step. `package.json` pins `engines.node >= 22.18.0`, and `.node-version` (`24`) drives both `fnm` / `nvm`-style local switching and `actions/setup-node` in CI.
- `erasableSyntaxOnly` forbids non-erasable constructs (`enum`, `namespace`, parameter properties) that type stripping cannot handle, and `verbatimModuleSyntax` forces `import type` for type-only imports so stripping never leaves a dangling runtime import.
- `tsc` runs with `noEmit`; it is purely a checker.

### Typed declarations for plain-JS modules

- The production modules in `web/` stay plain JavaScript (they are served and bundled by Vite unchanged). Each module under test gets a `.d.ts` sidecar; with `module: nodenext`, an import of `../../web/mistake-store.js` resolves to `mistake-store.d.ts` ahead of the `.js` file, so the tests are checked against precise signatures instead of inferred `any`.
- Inputs that arrive straight from corpus JSON and are validated at runtime (`quoteSpans`, `diyukSpan`, raw span arrays) are typed `unknown` rather than over-promising tuple shapes, which also lets the tests keep their deliberately malformed inputs (`["a", 5]`, `null`) without casts.
- Closed vocabularies are literal unions (`MistakeCategoryId`, `MistakeLang`, `SearchDomain`), nullable fields are explicit (`string | null`), and options bags use `readonly` optional properties so `exactOptionalPropertyTypes` is meaningful.

### Idiomatic strict test patterns

- `noUncheckedIndexedAccess` is satisfied with optional chaining on array heads (`getMistakes(storage)[0]?.id`) instead of non-null assertions.
- Nullable results are narrowed through `assert.ok(hit !== null)`, whose `asserts value` signature narrows the variable for the following assertions.
- Corpus shards are read through a small `MaamarShard` / `Citation` interface and a single `JSON.parse(...) as MaamarShard` boundary; directory traversal uses `fs.readdirSync(dir, { recursive: true, withFileTypes: true })` with `Dirent.parentPath`.
- The `localStorage` stand-in is a `MemoryStorage` class implementing the exported `MistakeStorage` interface with an ES private `#items` map.

### Linter: ESLint 10 + typescript-eslint (type-aware)

- Flat config via `defineConfig` / `globalIgnores` from `eslint/config`, with `parserOptions.projectService` for full type information and `reportUnusedDisableDirectives` / `reportUnusedInlineConfigs` set to `error`.
- Extends `@eslint/js` recommended, `strictTypeChecked`, and `stylisticTypeChecked`, then tightens further with `strict-boolean-expressions`, `switch-exhaustiveness-check`, `explicit-module-boundary-types`, `consistent-type-imports` / `consistent-type-exports`, `no-import-type-side-effects`, and `eqeqeq`.
- Two deliberate adjustments: `no-floating-promises` whitelists the `node:test` registration helpers (`test`, `describe`, `it`, hooks), whose returned promises are awaited by the runner itself, and `prefer-nullish-coalescing` ignores string primitives because `||` on corpus strings intentionally treats `""` as missing.
- Scope: TypeScript sources plus `eslint.config.js` itself (type-checked through `allowJs` + `checkJs`). The browser bundle sources (`web/*.js`, `public/`) and the Playwright UI specs (`tests/ui/`) are not yet migrated and are listed in `globalIgnores`.

### Commands

- `npm run typecheck` — `tsc -p tsconfig.json`.
- `npm run lint` / `npm run lint:fix` — ESLint with `--max-warnings=0`.
- `npm run test:unit` — `node --test "tests/js/**/*.test.ts"` (`14` tests, including the full-corpus highlight rendering sweep).
- `npm run check` — all three in sequence; mirrored by the `JS Unit Tests` GitHub Actions workflow.
