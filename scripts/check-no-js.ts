import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

/**
 * Enforces the repository-wide Zero-JavaScript policy:
 *  1. Zero tracked or untracked non-ignored `.js`, `.mjs`, `.cjs`, or `.jsx` files.
 *  2. Every `tsconfig*.json` keeps `noEmit: true` & `strict: true` (directly or via `extends`)
 *     and never enables `allowJs` or `checkJs`.
 */

const ROOT_DIR = path.resolve(import.meta.dirname, "..");
const JS_EXT_RE = /\.(?:js|mjs|cjs|jsx)$/i;
const IGNORED_DIRS = new Set([
  ".git",
  ".githooks",
  "node_modules",
  "dist",
  "playwright-report",
  "test-results",
  ".venv",
  "data",
  "local_db",
  "__pycache__",
  ".pytest_cache",
  ".ruff_cache",
  ".mypy_cache",
  ".hypothesis",
]);

function walkForJsFiles(dirPath: string, found: string[]): void {
  const entries = fs.readdirSync(dirPath, { withFileTypes: true });
  for (const entry of entries) {
    if (IGNORED_DIRS.has(entry.name)) continue;
    const full = path.join(dirPath, entry.name);
    if (entry.isDirectory()) {
      walkForJsFiles(full, found);
    } else if (entry.isFile() && JS_EXT_RE.test(entry.name)) {
      found.push(path.relative(ROOT_DIR, full).replace(/\\/g, "/"));
    }
  }
}

function collectGitJsFiles(): string[] {
  try {
    const tracked = execFileSync(
      "git",
      ["-c", "core.quotepath=false", "ls-files", "*.js", "*.mjs", "*.cjs", "*.jsx"],
      { cwd: ROOT_DIR, encoding: "utf8" },
    );
    const untracked = execFileSync(
      "git",
      [
        "-c",
        "core.quotepath=false",
        "ls-files",
        "--others",
        "--exclude-standard",
        "*.js",
        "*.mjs",
        "*.cjs",
        "*.jsx",
      ],
      { cwd: ROOT_DIR, encoding: "utf8" },
    );
    return `${tracked}\n${untracked}`
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line.length > 0);
  } catch {
    return [];
  }
}

function checkTsconfigs(): string[] {
  const errors: string[] = [];
  const entries = fs
    .readdirSync(ROOT_DIR)
    .filter((name) => /^tsconfig(?:\..+)?\.json$/.test(name))
    .sort();
  for (const name of entries) {
    const fullPath = path.join(ROOT_DIR, name);
    const readResult = ts.readConfigFile(fullPath, (p) => ts.sys.readFile(p));
    if (readResult.error) {
      errors.push(`${name}: invalid JSONC (${ts.flattenDiagnosticMessageText(readResult.error.messageText, " ")})`);
      continue;
    }
    const parsed = readResult.config as {
      readonly extends?: string;
      readonly compilerOptions?: Readonly<Record<string, unknown>>;
    };
    const opts = parsed.compilerOptions ?? {};
    if (opts["allowJs"] === true) {
      errors.push(`${name}: compilerOptions.allowJs must not be enabled`);
    }
    if (opts["checkJs"] === true) {
      errors.push(`${name}: compilerOptions.checkJs must not be enabled`);
    }
    if (opts["noEmit"] === false) {
      errors.push(`${name}: compilerOptions.noEmit must not be false`);
    }
    if (opts["strict"] === false) {
      errors.push(`${name}: compilerOptions.strict must not be false`);
    }
    if (typeof parsed.extends !== "string") {
      if (opts["noEmit"] !== true) {
        errors.push(`${name}: compilerOptions.noEmit must be explicitly true`);
      }
      if (opts["strict"] !== true) {
        errors.push(`${name}: compilerOptions.strict must be explicitly true`);
      }
    }
  }
  return errors;
}

const diskHits: string[] = [];
walkForJsFiles(ROOT_DIR, diskHits);
const allJsFiles = Array.from(new Set([...diskHits, ...collectGitJsFiles()])).sort();
const tsconfigErrors = checkTsconfigs();

if (allJsFiles.length > 0 || tsconfigErrors.length > 0) {
  const lines: string[] = ["ZERO-JAVASCRIPT POLICY VIOLATION:"];
  for (const rel of allJsFiles) {
    lines.push(`  - Forbidden JavaScript file: ${rel} (use strict TypeScript .ts/.tsx instead)`);
  }
  for (const err of tsconfigErrors) {
    lines.push(`  - ${err}`);
  }
  process.stderr.write(`${lines.join("\n")}\n`);
  process.exit(1);
}
