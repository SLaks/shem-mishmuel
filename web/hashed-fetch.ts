/**
 * Centralized `fetch()` gateway for all browser modules under `web/`.
 *
 * Direct `fetch()` / `window.fetch` / `globalThis.fetch` calls are banned by ESLint
 * (`shem-mishmuel/ban-raw-fetch`) and Python AST codebase guards outside this module
 * and `web/sw/sw.ts`.
 *
 * Three narrow, strictly validated entrypoints are provided:
 *  1. `hashedFetch(path, init)` / `resolveHashedUrl(path)`:
 *     For all non-Vite-bundled same-origin URLs (`/data/<path>`, `/sw.js`, `/fonts/<font>`, `/icons/<icon>`, etc.).
 *     Verifies `path` is registered in `web/hashed-url-registry.ts`, looks up its build-time
 *     `sha256_8` hash from `<script id="sm-url-hashes" type="application/json">` in the HTML DOM,
 *     throws if unregistered or unhashed, and requests `"/path?v=<sha256_8>"`.
 *  2. `viteBundledAssetFetch(assetUrl, init)`:
 *     For offline `CacheStorage` pre-warming of Rollup-fingerprinted `/assets/*-<hash>.<ext>` bundles
 *     that already carry a build-time content hash in their filename.
 *  3. `externalOriginFetch(httpsUrl, init)`:
 *     For allowlisted cross-origin external HTTPS APIs (`https://www.sefaria.org`), rejecting any
 *     relative or same-origin URL so local fetches can never bypass `hashedFetch()`.
 */

import {
  formatVersionedUrl,
  isRegisteredNonBundledUrl,
  isValidSha256Hex8,
  SHA256_8_PATTERN,
  normalizeNonBundledPathname,
  parseUrlHashMapJson,
  URL_HASH_SCRIPT_ID,
} from "./hashed-url-registry.ts";

/** Allowlisted cross-origin HTTPS API origins (live dictionary/topic lookup). */
export const ALLOWED_EXTERNAL_FETCH_ORIGINS: ReadonlySet<string> = new Set([
  "https://www.sefaria.org",
]);

/** Rollup-fingerprinted Vite asset path pattern (`/assets/<name>-<hash>.<ext>`). */
export const VITE_FINGERPRINTED_ASSET_PATH_PATTERN =
  /^\/assets\/.+-[A-Za-z0-9_-]{6,}\.[a-z0-9]+$/i;

let cachedDomHashMap: Readonly<Record<string, string>> | null = null;
let cachedDomScriptText: string | null = null;
let testingHashMapOverride: Readonly<Record<string, string>> | null = null;

/**
 * Override or reset the active URL hash map in hermetic Node unit tests (`tests/js/*.test.ts`)
 * where `document` is absent.
 */
export function setUrlHashesForTesting(
  hashes: Readonly<Record<string, string>> | null,
): void {
  if (hashes === null) {
    testingHashMapOverride = null;
    cachedDomHashMap = null;
    cachedDomScriptText = null;
    return;
  }
  const normalized: Record<string, string> = {};
  for (const [rawKey, hash] of Object.entries(hashes)) {
    const pathname = normalizeNonBundledPathname(rawKey);
    if (!SHA256_8_PATTERN.test(hash)) {
      throw new Error(`Invalid test sha256_8 hash "${hash}" for "${pathname}".`);
    }
    normalized[pathname] = hash;
  }
  testingHashMapOverride = normalized;
}

/**
 * Read and cache the `<script id="sm-url-hashes" type="application/json">` dictionary
 * embedded in the active HTML document (or the active test override).
 */
export function getEmbeddedUrlHashMap(): Readonly<Record<string, string>> {
  if (testingHashMapOverride !== null) {
    return testingHashMapOverride;
  }
  if (typeof document === "undefined") {
    throw new Error(
      `Cannot resolve build-time URL hashes without a DOM document (#${URL_HASH_SCRIPT_ID}) or setUrlHashesForTesting().`,
    );
  }
  const el = document.getElementById(URL_HASH_SCRIPT_ID);
  const rawText = el !== null ? el.textContent.trim() : "";
  if (el === null || rawText === "") {
    throw new Error(
      `Missing <script id="${URL_HASH_SCRIPT_ID}" type="application/json"> in HTML document; all non-Vite-bundled URLs require build-time hashes.`,
    );
  }
  if (cachedDomHashMap !== null && cachedDomScriptText === rawText) {
    return cachedDomHashMap;
  }
  const parsed = parseUrlHashMapJson(rawText);
  cachedDomScriptText = rawText;
  cachedDomHashMap = parsed;
  return parsed;
}

/**
 * Return the `sha256_8` hash embedded in `index.html` for `rawPath`, or `null` if absent
 * (or if no DOM/test hash map is mounted yet).
 */
export function tryGetEmbeddedUrlHash(rawPath: string): string | null {
  let pathname: string;
  try {
    pathname = normalizeNonBundledPathname(rawPath);
  } catch {
    return null;
  }
  if (!isRegisteredNonBundledUrl(pathname)) {
    return null;
  }
  try {
    const map = getEmbeddedUrlHashMap();
    return map[pathname] ?? null;
  } catch {
    return null;
  }
}

/**
 * Return true iff `rawPath` is a registered non-Vite-bundled URL with a build-time hash
 * present in the HTML document (or active test override).
 */
export function hasEmbeddedUrlHash(rawPath: string): boolean {
  return tryGetEmbeddedUrlHash(rawPath) !== null;
}

/**
 * List all `/data/<path>.json` corpus module paths (excluding `/data/asset_manifest.json`)
 * currently embedded in `<script id="sm-url-hashes" type="application/json">`.
 */
export function getEmbeddedDataUrlPaths(): readonly string[] {
  try {
    const map = getEmbeddedUrlHashMap();
    return Object.keys(map)
      .filter((p) => p.startsWith("/data/") && p.endsWith(".json") && p !== "/data/asset_manifest.json")
      .sort();
  } catch {
    return [];
  }
}

/**
 * Resolve a same-origin non-Vite-bundled URL (`"data/toc.json"` or `"/sw.js"`) to its
 * immutable content-versioned URL (`"/data/toc.json?v=<sha256_8>"`) using the build-time
 * hash map embedded in `index.html`.
 *
 * Throws immediately if the path is unregistered or missing from `#sm-url-hashes`.
 */
export function resolveHashedUrl(rawPath: string): string {
  const pathname = normalizeNonBundledPathname(rawPath);
  if (!isRegisteredNonBundledUrl(pathname)) {
    throw new Error(
      `Unregistered non-bundled URL "${pathname}". Register it in web/hashed-url-registry.ts before fetching.`,
    );
  }
  const map = getEmbeddedUrlHashMap();
  const hash = map[pathname];
  if (hash === undefined || !isValidSha256Hex8(hash)) {
    throw new Error(
      `Missing build-time content hash for "${pathname}" in <script id="${URL_HASH_SCRIPT_ID}">.`,
    );
  }
  return formatVersionedUrl(pathname, hash);
}

function getRuntimeFetch(): typeof globalThis.fetch {
  const fn = (globalThis as { readonly fetch?: unknown }).fetch;
  if (typeof fn !== "function") {
    throw new Error("Global Fetch API is unavailable in this runtime.");
  }
  return (fn as typeof globalThis.fetch).bind(globalThis);
}

/**
 * Fetch a registered same-origin non-Vite-bundled URL with its mandatory build-time
 * `?v=<sha256_8>` hash looked up from `index.html`.
 */
export async function hashedFetch(
  rawPath: string,
  init?: RequestInit,
): Promise<Response> {
  const versionedUrl = resolveHashedUrl(rawPath);
  const fetchFn = getRuntimeFetch();
  return init !== undefined ? fetchFn(versionedUrl, init) : fetchFn(versionedUrl);
}

/**
 * Fetch an already-fingerprinted Vite `/assets/<name>-<hash>.<ext>` bundle URL
 * (used exclusively when warming offline `CacheStorage` for active JS/CSS shell chunks).
 */
export async function viteBundledAssetFetch(
  assetUrl: string,
  init?: RequestInit,
): Promise<Response> {
  let parsed: URL;
  try {
    const base =
      typeof window !== "undefined" ? window.location.origin : "https://shem-mishmuel.slaks.net";
    parsed = new URL(assetUrl, base);
  } catch (err: unknown) {
    throw new Error(`Invalid Vite asset URL "${assetUrl}".`, { cause: err });
  }
  if (
    typeof window !== "undefined" &&
    parsed.origin !== window.location.origin
  ) {
    throw new Error(`Vite asset URL must be same-origin: "${assetUrl}".`);
  }
  if (!VITE_FINGERPRINTED_ASSET_PATH_PATTERN.test(parsed.pathname)) {
    throw new Error(
      `Refusing unhashed asset fetch "${parsed.pathname}"; only Rollup-fingerprinted /assets/*-<hash>.<ext> paths are permitted.`,
    );
  }
  const fetchFn = getRuntimeFetch();
  return init !== undefined ? fetchFn(assetUrl, init) : fetchFn(assetUrl);
}

/**
 * Fetch an allowlisted cross-origin external HTTPS API (`https://www.sefaria.org/api/...`).
 * Rejects relative paths, non-HTTPS protocols, same-origin URLs, and unlisted origins.
 */
export async function externalOriginFetch(
  httpsUrl: string,
  init?: RequestInit,
): Promise<Response> {
  if (!httpsUrl.startsWith("https://")) {
    throw new Error(
      `externalOriginFetch requires an explicit https:// URL (got "${httpsUrl}"). Use hashedFetch() for same-origin URLs.`,
    );
  }
  let parsed: URL;
  try {
    parsed = new URL(httpsUrl);
  } catch (err: unknown) {
    throw new Error(`Malformed external HTTPS URL "${httpsUrl}".`, { cause: err });
  }
  if (
    typeof window !== "undefined" &&
    parsed.origin === window.location.origin
  ) {
    throw new Error(
      `Same-origin URL "${httpsUrl}" cannot use externalOriginFetch(); register it and use hashedFetch().`,
    );
  }
  if (!ALLOWED_EXTERNAL_FETCH_ORIGINS.has(parsed.origin)) {
    throw new Error(
      `External origin "${parsed.origin}" is not in ALLOWED_EXTERNAL_FETCH_ORIGINS.`,
    );
  }
  const fetchFn = getRuntimeFetch();
  return init !== undefined ? fetchFn(httpsUrl, init) : fetchFn(httpsUrl);
}
