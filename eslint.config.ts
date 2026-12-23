import css from "@eslint/css";
import eslint from "@eslint/js";
import eslintReact from "@eslint-react/eslint-plugin";
import pluginQuery from "@tanstack/eslint-plugin-query";
import type { Rule } from "eslint";
import jsxA11yX from "eslint-plugin-jsx-a11y-x";
import playwright from "eslint-plugin-playwright";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import { defineConfig, globalIgnores } from "eslint/config";
import tseslint from "typescript-eslint";

/**
 * Custom CSS rule: disallow descendant `[dir="rtl"] ...` / `[dir="ltr"] ...`
 * selectors, because `<html dir="rtl">` persists in English mode.
 */
const noDescendantDirSelectorRule: Rule.RuleModule = {
  meta: {
    type: "problem",
    docs: {
      description:
        "Disallow descendant [dir='rtl']/[dir='ltr'] selectors; use :dir(rtl) / :dir(ltr) instead.",
    },
    messages: {
      noDescendantDir:
        'Avoid descendant `[dir="{{dir}}"]` selectors because `<html dir="rtl">` persists in English mode. Use `:dir({{dir}})` instead.',
    },
    schema: [],
  },
  create(context) {
    return {
      Selector(node: unknown) {
        const typedNode = node as Rule.Node;
        const raw = context.sourceCode.getText(typedNode);
        const match = /\[dir\s*=\s*["']?(rtl|ltr)["']?\]\s*[>+~\s](?=\S)/i.exec(raw);
        const dir = match?.[1];
        if (dir) {
          context.report({
            node: typedNode,
            messageId: "noDescendantDir",
            data: { dir: dir.toLowerCase() },
          });
        }
      },
    };
  },
};

function unwrapTsExpressions(node: Record<string, unknown>): Record<string, unknown> {
  let curr = node;
  while (
    curr["type"] === "TSAsExpression" ||
    curr["type"] === "TSTypeAssertion" ||
    curr["type"] === "TSNonNullExpression" ||
    curr["type"] === "TSSatisfiesExpression" ||
    curr["type"] === "ParenthesizedExpression"
  ) {
    const inner = curr["expression"];
    if (typeof inner !== "object" || inner === null) {
      break;
    }
    curr = inner as Record<string, unknown>;
  }
  return curr;
}

/**
 * Custom TS/React rule: ban direct `fetch`, `window.fetch`, `globalThis.fetch`, or
 * `(globalThis as ...).fetch` references in `web/` outside `web/hashed-fetch.ts` and `web/sw/sw.ts`.
 * Enforces that every fetched URL is registered with a build-time hash in `index.html`.
 */
const noRawFetchRule: Rule.RuleModule = {
  meta: {
    type: "problem",
    docs: {
      description:
        "Ban raw fetch() in web/; route through hashedFetch(), viteBundledAssetFetch(), or externalOriginFetch() in web/hashed-fetch.ts.",
    },
    messages: {
      noRawFetch:
        "Direct fetch() is banned in web/. Register non-Vite-bundled URLs in web/hashed-url-registry.ts and call hashedFetch() (or externalOriginFetch() / viteBundledAssetFetch()) from web/hashed-fetch.ts so every fetched URL carries a build-time hash.",
    },
    schema: [],
  },
  create(context) {
    return {
      Program(programNode) {
        const globalScope = context.sourceCode.getScope(programNode);
        for (const throughRef of globalScope.through) {
          if (throughRef.identifier.name === "fetch") {
            context.report({
              node: throughRef.identifier as unknown as Rule.Node,
              messageId: "noRawFetch",
            });
          }
        }
        const fetchVar = globalScope.set.get("fetch");
        if (fetchVar?.defs.length === 0) {
          for (const ref of fetchVar.references) {
            context.report({
              node: ref.identifier as unknown as Rule.Node,
              messageId: "noRawFetch",
            });
          }
        }
      },
      MemberExpression(node) {
        const rec = node as unknown as Record<string, unknown>;
        const prop = rec["property"] as Record<string, unknown> | undefined;
        const computed = rec["computed"] === true;
        const isFetchProp =
          (!computed && prop?.["type"] === "Identifier" && prop["name"] === "fetch") ||
          (computed && prop?.["type"] === "Literal" && prop["value"] === "fetch");
        if (!isFetchProp) {
          return;
        }
        const rawObj = rec["object"];
        if (typeof rawObj !== "object" || rawObj === null) {
          return;
        }
        const targetObj = unwrapTsExpressions(rawObj as Record<string, unknown>);
        if (
          targetObj["type"] === "Identifier" &&
          (targetObj["name"] === "globalThis" ||
            targetObj["name"] === "window" ||
            targetObj["name"] === "self")
        ) {
          context.report({
            node: node as unknown as Rule.Node,
            messageId: "noRawFetch",
          });
        }
      },
    };
  },
};

export default defineConfig(
  globalIgnores([
    ".githooks/**",
    "dist/**",
    "playwright-report/**",
    "test-results/**",
    ".venv/**",
    "data/**",
    "local_db/**",
  ]),
  {
    name: "shem-mishmuel/ban-javascript-files",
    files: ["**/*.js", "**/*.mjs", "**/*.cjs", "**/*.jsx"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: "Program",
          message:
            "JavaScript files (.js/.mjs/.cjs/.jsx) are banned in this repository. Author strict TypeScript (.ts/.tsx) instead.",
        },
      ],
    },
  },
  {
    name: "shem-mishmuel/typescript",
    files: ["**/*.ts", "**/*.tsx"],
    extends: [
      eslint.configs.recommended,
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
    ],
    languageOptions: {
      parserOptions: {
        project: [
          "./tsconfig.json",
          "./tsconfig.node.json",
          "./tsconfig.web.json",
          "./tsconfig.sw.json",
        ],
        tsconfigRootDir: import.meta.dirname,
      },
    },
    linterOptions: {
      reportUnusedDisableDirectives: "error",
      reportUnusedInlineConfigs: "error",
    },
    rules: {
      // `node:test` registration helpers return promises the runner awaits itself.
      "@typescript-eslint/no-floating-promises": [
        "error",
        {
          allowForKnownSafeCalls: [
            {
              from: "package",
              package: "node:test",
              name: [
                "test",
                "it",
                "describe",
                "suite",
                "before",
                "after",
                "beforeEach",
                "afterEach",
              ],
            },
          ],
        },
      ],
      // `||` on strings intentionally treats "" as missing (corpus fields are often blank).
      "@typescript-eslint/prefer-nullish-coalescing": [
        "error",
        { ignorePrimitives: { string: true } },
      ],
      "@typescript-eslint/consistent-type-imports": ["error", { fixStyle: "separate-type-imports" }],
      "@typescript-eslint/consistent-type-exports": "error",
      "@typescript-eslint/no-import-type-side-effects": "error",
      "@typescript-eslint/switch-exhaustiveness-check": "error",
      "@typescript-eslint/explicit-module-boundary-types": "error",
      "@typescript-eslint/strict-boolean-expressions": [
        "error",
        {
          allowString: true,
          allowNumber: false,
          allowNullableObject: true,
          allowNullableString: true,
        },
      ],
      eqeqeq: ["error", "always"],
      "no-console": "error",
      "prefer-const": "error",
      "object-shorthand": "error",
    },
  },
  {
    name: "shem-mishmuel/dom-safety",
    files: ["web/**/*.ts", "web/**/*.tsx"],
    rules: {
      "no-restricted-properties": [
        "error",
        {
          property: "innerHTML",
          message: "Direct innerHTML writes are banned in web/; build typed DOM/JSX nodes instead.",
        },
        {
          property: "outerHTML",
          message: "Direct outerHTML writes are banned in web/; build typed DOM/JSX nodes instead.",
        },
      ],
    },
  },
  {
    name: "shem-mishmuel/ban-raw-fetch",
    files: ["web/**/*.ts", "web/**/*.tsx"],
    ignores: ["web/hashed-fetch.ts", "web/sw/**/*.ts"],
    plugins: {
      smFetchGuard: {
        rules: {
          "no-raw-fetch": noRawFetchRule,
        },
      },
    },
    rules: {
      "smFetchGuard/no-raw-fetch": "error",
    },
  },
  {
    name: "shem-mishmuel/react-web",
    files: ["web/src/**/*.ts", "web/src/**/*.tsx"],
    extends: [
      reactHooks.configs.flat["recommended-latest"],
      reactRefresh.configs.vite,
      eslintReact.configs["recommended-type-checked"],
      jsxA11yX.configs.recommended,
      ...pluginQuery.configs["flat/recommended-strict"],
    ],
    rules: {
      // Covered by react-hooks/exhaustive-deps from eslint-plugin-react-hooks v7.
      "@eslint-react/exhaustive-deps": "off",
      "no-restricted-syntax": [
        "error",
        {
          selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']",
          message: "dangerouslySetInnerHTML is banned in web/src; build typed React nodes instead.",
        },
      ],
    },
  },
  {
    name: "shem-mishmuel/hermetic-ts-unit-tests",
    files: ["tests/js/**/*.test.ts"],
    rules: {
      "no-restricted-imports": [
        "error",
        {
          paths: [
            {
              name: "node:fs",
              message:
                "TS unit tests (*.test.ts) must stay hermetic with zero live data/ reads. Use tests/js/fixtures/sampleMaamar.ts or move live corpus checks to tests/js/*.contract.ts.",
            },
            {
              name: "fs",
              message:
                "TS unit tests (*.test.ts) must stay hermetic with zero live data/ reads. Use tests/js/fixtures/sampleMaamar.ts or move live corpus checks to tests/js/*.contract.ts.",
            },
            {
              name: "node:fs/promises",
              message:
                "TS unit tests (*.test.ts) must stay hermetic with zero live data/ reads. Use tests/js/fixtures/sampleMaamar.ts or move live corpus checks to tests/js/*.contract.ts.",
            },
            {
              name: "fs/promises",
              message:
                "TS unit tests (*.test.ts) must stay hermetic with zero live data/ reads. Use tests/js/fixtures/sampleMaamar.ts or move live corpus checks to tests/js/*.contract.ts.",
            },
          ],
        },
      ],
    },
  },
  {
    name: "shem-mishmuel/playwright-ui",
    files: ["tests/ui/**/*.ts"],
    extends: [playwright.configs["flat/recommended"]],
  },
  {
    name: "shem-mishmuel/css",
    files: ["web/**/*.css"],
    language: "css/css",
    plugins: {
      css,
      local: {
        rules: {
          "no-descendant-dir-selector": noDescendantDirSelectorRule,
        },
      },
    },
    extends: [css.configs.recommended],
    rules: {
      "css/no-invalid-properties": ["error", { allowUnknownVariables: true }],
      "css/use-baseline": [
        "error",
        {
          available: "newly",
          allowProperties: ["overscroll-behavior", "user-select", "box-decoration-break", "resize"],
          allowPropertyValues: {
            "text-wrap": ["pretty"],
            "word-break": ["break-word"],
            "font-family": ["ui-monospace"],
          },
        },
      ],
      "css/prefer-logical-properties": [
        "error",
        {
          allowProperties: [
            "top",
            "bottom",
            "width",
            "height",
            "min-width",
            "max-width",
            "min-height",
            "max-height",
            "margin-top",
            "margin-bottom",
            "padding-top",
            "padding-bottom",
            "border-top",
            "border-top-color",
            "border-top-style",
            "border-top-width",
            "border-bottom",
            "border-bottom-color",
            "border-bottom-style",
            "border-bottom-width",
            "overflow-y",
            "overscroll-behavior-y",
            "scroll-margin-top",
            "scroll-margin-bottom",
            "scroll-padding-top",
            "scroll-padding-bottom",
          ],
          allowUnits: ["dvh", "vh", "vw", "svh", "lvh", "dvw", "svw", "lvw"],
        },
      ],
      "local/no-descendant-dir-selector": "error",
    },
  },
);
