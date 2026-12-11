// @ts-check
import eslint from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import tseslint from "typescript-eslint";

export default defineConfig(
  globalIgnores([
    "dist/**",
    "playwright-report/**",
    "test-results/**",
    ".venv/**",
    "data/**",
    "local_db/**",
    // Browser bundle sources and Playwright UI specs are not yet migrated to TypeScript.
    "public/**",
    "web/**/*.js",
    "tests/ui/**",
    "*.config.js",
    "!eslint.config.js",
  ]),
  {
    name: "shem-mishmuel/typescript",
    files: ["**/*.ts", "eslint.config.js"],
    extends: [eslint.configs.recommended, tseslint.configs.strictTypeChecked, tseslint.configs.stylisticTypeChecked],
    languageOptions: {
      parserOptions: {
        projectService: true,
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
            { from: "package", package: "node:test", name: ["test", "it", "describe", "suite", "before", "after", "beforeEach", "afterEach"] },
          ],
        },
      ],
      // `||` on strings intentionally treats "" as missing (corpus fields are often blank).
      "@typescript-eslint/prefer-nullish-coalescing": ["error", { ignorePrimitives: { string: true } }],
      "@typescript-eslint/consistent-type-imports": ["error", { fixStyle: "separate-type-imports" }],
      "@typescript-eslint/consistent-type-exports": "error",
      "@typescript-eslint/no-import-type-side-effects": "error",
      "@typescript-eslint/switch-exhaustiveness-check": "error",
      "@typescript-eslint/explicit-module-boundary-types": "error",
      "@typescript-eslint/strict-boolean-expressions": [
        "error",
        { allowString: true, allowNumber: false, allowNullableObject: true, allowNullableString: true },
      ],
      eqeqeq: ["error", "always"],
      "no-console": "error",
      "prefer-const": "error",
      "object-shorthand": "error",
    },
  },
);
