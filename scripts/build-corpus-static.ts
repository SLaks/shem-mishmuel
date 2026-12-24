import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import {
  assertUrlHashMapMatchesRegistry,
  formatVersionedUrl,
  injectUrlHashesIntoHtml,
  NON_WEB_PUBLIC_FILES,
  parseUrlHashMapJson,
  REGISTERED_STATIC_URLS,
  URL_HASH_SCRIPT_ID,
} from "../web/hashed-url-registry.ts";

export interface BuiltAssetFileEntry {
  readonly sha256_8: string;
  readonly size_bytes: number;
}

export interface BuiltAssetManifest {
  readonly schema_version: "1.0.0";
  readonly generated_at: string;
  readonly total_files: number;
  readonly total_bytes: number;
  readonly files: Readonly<Record<string, BuiltAssetFileEntry>>;
}

/**
 * Monolithic or meta paths omitted from `dist/data/` and `/data/asset_manifest.json`.
 * `data/indexes/sources.json` (7.14 MB) is 100% duplicated by `sources_manifest.json` + `data/indexes/sources/*.json`.
 */
export const EXCLUDED_WEB_DATA_PATHS: ReadonlySet<string> = new Set([
  "/data/indexes/sources.json",
  "/data/asset_manifest.json",
  "/data/gold_overrides.json",
]);

export const DIST_ASSETS_HARD_LIMIT_BYTES = 5_000_000;
export const DIST_DATA_HARD_LIMIT_BYTES = 800_000_000;
export const DIST_INDEX_HTML_GZIP_HARD_LIMIT_BYTES = 65 * 1024;

const APP_ENTRY_CHUNK_RE = /^(?:main|index|demo|d[123]-)[A-Za-z0-9_-]*\.js$/;
const BUNDLED_CORPUS_MARKERS: readonly string[] = [
  "sefaria_segment_ref",
  "citations_verified_deterministic",
  "sources_shard_pattern",
  "halacha_bridge_graph",
];

interface CachedFileHash {
  readonly mtimeMs: number;
  readonly size: number;
  readonly entry: BuiltAssetFileEntry;
}

const devHashCache = new Map<string, CachedFileHash>();

export function sha256Hex8(buf: Buffer | string): string {
  return crypto.createHash("sha256").update(buf).digest("hex").slice(0, 8);
}

function getCachedFileEntry(absFile: string): {
  readonly mtimeMs: number;
  readonly entry: BuiltAssetFileEntry;
} {
  const st = fs.statSync(absFile);
  const prev = devHashCache.get(absFile);
  if (prev?.mtimeMs === st.mtimeMs && prev.size === st.size) {
    return { mtimeMs: st.mtimeMs, entry: prev.entry };
  }
  const raw = fs.readFileSync(absFile);
  const entry: BuiltAssetFileEntry = {
    sha256_8: sha256Hex8(raw),
    size_bytes: st.size,
  };
  devHashCache.set(absFile, { mtimeMs: st.mtimeMs, size: st.size, entry });
  return { mtimeMs: st.mtimeMs, entry };
}

function walkAllFiles(rootDir: string): string[] {
  if (!fs.existsSync(rootDir)) {
    return [];
  }
  const entries = fs.readdirSync(rootDir, { recursive: true, withFileTypes: true });
  const out: string[] = [];
  for (const ent of entries) {
    if (ent.isFile()) {
      out.push(path.join(ent.parentPath, ent.name));
    }
  }
  out.sort();
  return out;
}

function walkJsonFiles(rootDataDir: string): string[] {
  return walkAllFiles(rootDataDir).filter((p) => p.endsWith(".json"));
}

function toWebPath(baseDir: string, absFile: string, prefix = "/"): string {
  const rel = path.relative(baseDir, absFile).split(path.sep).join("/");
  const cleanPrefix = prefix.endsWith("/") ? prefix : `${prefix}/`;
  return `${cleanPrefix}${rel}`;
}

function toWebDataKey(rootDataDir: string, absFile: string): string {
  return toWebPath(rootDataDir, absFile, "/data/");
}

export function isExcludedWebDataPath(webPath: string): boolean {
  return EXCLUDED_WEB_DATA_PATHS.has(webPath);
}

function readCorpusGeneratedAt(rootDataDir: string, fallbackEpochMs: number): string {
  const manifestPath = path.join(rootDataDir, "manifest.json");
  if (fs.existsSync(manifestPath)) {
    try {
      const doc = JSON.parse(fs.readFileSync(manifestPath, "utf8")) as {
        readonly generated_at?: unknown;
      };
      if (typeof doc.generated_at === "string" && doc.generated_at.trim() !== "") {
        return doc.generated_at.trim();
      }
    } catch {
      // Fall through to deterministic mtime timestamp
    }
  }
  return new Date(Math.max(0, Math.trunc(fallbackEpochMs))).toISOString();
}

/**
 * Fast mtime-cached `/data/asset_manifest.json` synthesizer for `vite` dev server & Playwright E2E.
 * Uses deterministic content/mtime-derived `generated_at` so `/data/asset_manifest.json`'s own
 * `sha256_8` hash stays stable across requests during a dev session unless a `data/` file changes.
 */
export function buildDevAssetManifest(rootDataDir: string): BuiltAssetManifest {
  const absFiles = walkJsonFiles(rootDataDir);
  const files: Record<string, BuiltAssetFileEntry> = {};
  let totalBytes = 0;
  let totalFiles = 0;
  let maxMtimeMs = 0;

  for (const absFile of absFiles) {
    const webKey = toWebDataKey(rootDataDir, absFile);
    if (isExcludedWebDataPath(webKey)) {
      continue;
    }
    const { mtimeMs, entry } = getCachedFileEntry(absFile);
    if (mtimeMs > maxMtimeMs) {
      maxMtimeMs = mtimeMs;
    }
    files[webKey] = entry;
    totalBytes += entry.size_bytes;
    totalFiles += 1;
  }

  return {
    schema_version: "1.0.0",
    generated_at: readCorpusGeneratedAt(rootDataDir, maxMtimeMs),
    total_files: totalFiles,
    total_bytes: totalBytes,
    files,
  };
}

/**
 * Compute mtime-cached `sha256_8` hashes for all browser-accessible `public/<asset>` assets.
 */
export function buildPublicAssetHashes(publicDir: string): Record<string, string> {
  const hashes: Record<string, string> = {};
  for (const absFile of walkAllFiles(publicDir)) {
    const webKey = toWebPath(publicDir, absFile, "/");
    if (NON_WEB_PUBLIC_FILES.has(webKey)) {
      continue;
    }
    hashes[webKey] = getCachedFileEntry(absFile).entry.sha256_8;
  }
  return hashes;
}

/**
 * Build the complete versioned Service Worker precache URL list (`__SM_SHELL_URLS__`)
 * from `public/` asset hashes so `web/sw/sw.ts` caches the exact `?v=<sha8>` shell URLs.
 */
export function buildServiceWorkerPrecacheUrls(
  publicHashes: Readonly<Record<string, string>>,
): readonly string[] {
  const shellStaticPaths: readonly string[] = [
    REGISTERED_STATIC_URLS.sblHebrewFont,
    REGISTERED_STATIC_URLS.siteWebmanifest,
    REGISTERED_STATIC_URLS.faviconSvg,
    REGISTERED_STATIC_URLS.faviconIco,
    REGISTERED_STATIC_URLS.icon192,
    REGISTERED_STATIC_URLS.icon512,
  ];
  const urls: string[] = ["/", "/index.html"];
  for (const p of shellStaticPaths) {
    const hash = publicHashes[p];
    if (hash !== undefined) {
      urls.push(formatVersionedUrl(p, hash));
    }
  }
  return urls;
}

/**
 * Build and validate the complete non-Vite-bundled URL hash map for `vite` dev server
 * (`transformIndexHtml`) and `corpus-smoke.contract.ts`.
 */
export function buildDevNonBundledUrlHashes(options: {
  readonly rootDir: string;
  readonly swCode?: string;
}): Readonly<Record<string, string>> {
  const publicDir = path.resolve(options.rootDir, "public");
  const dataDir = path.resolve(options.rootDir, "data");
  const flatHashes: Record<string, string> = buildPublicAssetHashes(publicDir);

  if (options.swCode !== undefined) {
    flatHashes[REGISTERED_STATIC_URLS.serviceWorker] = sha256Hex8(options.swCode);
  }

  const devManifest = buildDevAssetManifest(dataDir);
  for (const [dataKey, entry] of Object.entries(devManifest.files)) {
    flatHashes[dataKey] = entry.sha256_8;
  }
  flatHashes[REGISTERED_STATIC_URLS.assetManifest] = sha256Hex8(
    JSON.stringify(devManifest),
  );

  assertUrlHashMapMatchesRegistry(flatHashes, {
    requireServiceWorker: options.swCode !== undefined,
  });
  return flatHashes;
}

/**
 * Emit minified reader-facing JSON files into `dist/data/<path>` and write `dist/data/asset_manifest.json`.
 */
export function emitMinifiedStaticData(
  rootDataDir: string,
  distDataDir: string,
): BuiltAssetManifest {
  fs.rmSync(distDataDir, { recursive: true, force: true });
  fs.mkdirSync(distDataDir, { recursive: true });

  const absFiles = walkJsonFiles(rootDataDir);
  const files: Record<string, BuiltAssetFileEntry> = {};
  let totalBytes = 0;
  let totalFiles = 0;
  let maxMtimeMs = 0;

  for (const absFile of absFiles) {
    const webKey = toWebDataKey(rootDataDir, absFile);
    if (isExcludedWebDataPath(webKey)) {
      continue;
    }
    const st = fs.statSync(absFile);
    if (st.mtimeMs > maxMtimeMs) {
      maxMtimeMs = st.mtimeMs;
    }
    const relFromData = path.relative(rootDataDir, absFile);
    const destPath = path.join(distDataDir, relFromData);
    fs.mkdirSync(path.dirname(destPath), { recursive: true });

    const parsed: unknown = JSON.parse(fs.readFileSync(absFile, "utf8"));
    const minifiedBuf = Buffer.from(JSON.stringify(parsed), "utf8");
    fs.writeFileSync(destPath, minifiedBuf);

    const entry: BuiltAssetFileEntry = {
      sha256_8: sha256Hex8(minifiedBuf),
      size_bytes: minifiedBuf.byteLength,
    };
    files[webKey] = entry;
    totalBytes += entry.size_bytes;
    totalFiles += 1;
  }

  const manifest: BuiltAssetManifest = {
    schema_version: "1.0.0",
    generated_at: readCorpusGeneratedAt(rootDataDir, maxMtimeMs),
    total_files: totalFiles,
    total_bytes: totalBytes,
    files,
  };
  fs.writeFileSync(
    path.join(distDataDir, "asset_manifest.json"),
    Buffer.from(JSON.stringify(manifest), "utf8"),
  );
  return manifest;
}

/**
 * Stamp `?v=<sha8>` onto icon `src` URLs inside `dist/site.webmanifest` BEFORE hashing
 * `dist/site.webmanifest` itself so installed PWA icons also bust HTTP caches cleanly.
 */
export function stampDistWebmanifestIcons(distDir: string): void {
  const manifestPath = path.join(distDir, "site.webmanifest");
  if (!fs.existsSync(manifestPath)) {
    return;
  }
  const raw = JSON.parse(fs.readFileSync(manifestPath, "utf8")) as {
    icons?: { src?: string }[];
  };
  if (Array.isArray(raw.icons)) {
    for (const icon of raw.icons) {
      const cleanSrc = icon.src?.split("?", 1)[0] ?? "";
      if (!cleanSrc.startsWith("/")) continue;
      const iconDiskPath = path.join(distDir, cleanSrc.slice(1));
      if (fs.existsSync(iconDiskPath) && fs.statSync(iconDiskPath).isFile()) {
        const iconHash = sha256Hex8(fs.readFileSync(iconDiskPath));
        icon.src = formatVersionedUrl(cleanSrc, iconHash);
      }
    }
  }
  fs.writeFileSync(manifestPath, `${JSON.stringify(raw, null, 2)}\n`, "utf8");
}

/**
 * Walk 100% of emitted files in `dist/` outside `*.html`, `dist/assets/<chunk>` (already Rollup-hashed),
 * and `NON_WEB_PUBLIC_FILES`, compute their exact `sha256_8` content hashes, and enforce two-way
 * coverage against `web/hashed-url-registry.ts`.
 */
export function collectDistNonBundledUrlHashes(
  distDir: string,
): Readonly<Record<string, string>> {
  const flatHashes: Record<string, string> = {};
  for (const absFile of walkAllFiles(distDir)) {
    const webKey = toWebPath(distDir, absFile, "/");
    if (
      webKey.endsWith(".html") ||
      webKey.startsWith("/assets/") ||
      NON_WEB_PUBLIC_FILES.has(webKey)
    ) {
      continue;
    }
    flatHashes[webKey] = sha256Hex8(fs.readFileSync(absFile));
  }
  assertUrlHashMapMatchesRegistry(flatHashes, { requireServiceWorker: true });
  return flatHashes;
}

/**
 * Stamp non-Vite-bundled `<link>` / `og:image` attributes and inject
 * `<script id="sm-url-hashes" type="application/json">` into every HTML file in `dist/`,
 * then copy `dist/index.html` to `dist/404.html` so GitHub Pages deep links receive identical hashes.
 */
export function stampDistHtmlFilesWithUrlHashes(
  distDir: string,
  flatHashes: Readonly<Record<string, string>>,
): void {
  const htmlFiles = walkAllFiles(distDir).filter(
    (absFile) => absFile.endsWith(".html") && path.basename(absFile) !== "404.html",
  );
  for (const htmlFile of htmlFiles) {
    const original = fs.readFileSync(htmlFile, "utf8");
    const stamped = injectUrlHashesIntoHtml(original, flatHashes);
    fs.writeFileSync(htmlFile, stamped, "utf8");
  }
  const indexHtmlPath = path.join(distDir, "index.html");
  if (fs.existsSync(indexHtmlPath)) {
    fs.copyFileSync(indexHtmlPath, path.join(distDir, "404.html"));
  }
}

function sumDirectoryBytes(dirPath: string): number {
  if (!fs.existsSync(dirPath)) {
    return 0;
  }
  const entries = fs.readdirSync(dirPath, { recursive: true, withFileTypes: true });
  let total = 0;
  for (const ent of entries) {
    if (ent.isFile()) {
      total += fs.statSync(path.join(ent.parentPath, ent.name)).size;
    }
  }
  return total;
}

/**
 * Verify that an emitted HTML file embeds `<script id="sm-url-hashes" type="application/json">`
 * matching `expectedHashes` and has zero unhashed local `<link href="/...">` tags.
 */
export function assertHtmlEmbedsAllNonBundledHashes(
  htmlContent: string,
  htmlLabel: string,
  expectedHashes: Readonly<Record<string, string>>,
): void {
  const scriptRe = new RegExp(
    `<script\\s+id=["']${URL_HASH_SCRIPT_ID}["']\\s+type=["']application/json["']>([\\s\\S]*?)<\\/script>`,
  );
  const match = scriptRe.exec(htmlContent);
  const rawJson = match?.[1];
  if (rawJson === undefined || rawJson.trim() === "") {
    throw new Error(
      `[url-hash-registry] ${htmlLabel} is missing <script id="${URL_HASH_SCRIPT_ID}" type="application/json">.`,
    );
  }
  const parsedHashes = parseUrlHashMapJson(rawJson);
  assertUrlHashMapMatchesRegistry(parsedHashes, { requireServiceWorker: true });

  for (const [expectedPath, expectedHash] of Object.entries(expectedHashes)) {
    if (parsedHashes[expectedPath] !== expectedHash) {
      throw new Error(
        `[url-hash-registry] Hash mismatch in ${htmlLabel} for "${expectedPath}": expected "${expectedHash}", got "${String(parsedHashes[expectedPath])}".`,
      );
    }
  }

  // Every same-origin `<link ... href="/...">` in built HTML must either be Rollup-fingerprinted `/assets/...` or carry `?v=<sha8>`
  const linkHrefRe = /<link\b[^>]*\bhref=["'](\/[^"']+)["'][^>]*>/g;
  let linkMatch = linkHrefRe.exec(htmlContent);
  while (linkMatch !== null) {
    const href = linkMatch[1] ?? "";
    if (!href.startsWith("/assets/")) {
      const [pathname, query] = href.split("?", 2);
      const expectedHash = pathname !== undefined ? expectedHashes[pathname] : undefined;
      if (expectedHash === undefined || query !== `v=${expectedHash}`) {
        throw new Error(
          `[url-hash-registry] Unhashed or mismatched <link href="${href}"> in ${htmlLabel} (expected "${String(pathname)}?v=${String(expectedHash)}").`,
        );
      }
    }
    linkMatch = linkHrefRe.exec(htmlContent);
  }
}

/**
 * Hard build-time scale & caching guard preventing `import.meta.glob("/data/...")` regressions,
 * Pages artifact overflow, or unhashed non-Vite-bundled URLs in `dist/index.html` / `dist/404.html`.
 */
export function assertDistScaleBudgets(
  distDir: string,
  expectedNonBundledHashes?: Readonly<Record<string, string>>,
): {
  readonly distAssetsBytes: number;
  readonly distDataBytes: number;
  readonly distIndexHtmlGzipBytes: number;
} {
  const assetsDir = path.join(distDir, "assets");
  const dataDir = path.join(distDir, "data");
  const distAssetsBytes = sumDirectoryBytes(assetsDir);
  const distDataBytes = sumDirectoryBytes(dataDir);

  if (fs.existsSync(assetsDir)) {
    const jsFiles = fs
      .readdirSync(assetsDir)
      .filter((name) => name.endsWith(".js") && !APP_ENTRY_CHUNK_RE.test(name));
    for (const jsName of jsFiles) {
      const content = fs.readFileSync(path.join(assetsDir, jsName), "utf8");
      if (BUNDLED_CORPUS_MARKERS.some((marker) => content.includes(marker))) {
        throw new Error(
          `[scale-budget] Corpus JSON payload detected inside Rollup bundle chunk dist/assets/${jsName}. ` +
            "Never bundle /data/**/*.json via import.meta.glob; serve static JSON from dist/data/.",
        );
      }
    }
  }

  if (distAssetsBytes >= DIST_ASSETS_HARD_LIMIT_BYTES) {
    throw new Error(
      `[scale-budget] dist/assets/ total size (${String(distAssetsBytes)} B) exceeds 5 MB ceiling (${String(DIST_ASSETS_HARD_LIMIT_BYTES)} B). ` +
        "See .agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets.",
    );
  }

  if (distDataBytes >= DIST_DATA_HARD_LIMIT_BYTES) {
    throw new Error(
      `[scale-budget] dist/data/ total size (${String(distDataBytes)} B) exceeds 800 MB GitHub Pages safety ceiling (${String(DIST_DATA_HARD_LIMIT_BYTES)} B). ` +
        "See .agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets.",
    );
  }

  const indexHtmlPath = path.join(distDir, "index.html");
  const notFoundHtmlPath = path.join(distDir, "404.html");
  let distIndexHtmlGzipBytes = 0;
  if (fs.existsSync(indexHtmlPath)) {
    const indexHtmlBuf = fs.readFileSync(indexHtmlPath);
    distIndexHtmlGzipBytes = zlib.gzipSync(indexHtmlBuf).byteLength;
    if (distIndexHtmlGzipBytes >= DIST_INDEX_HTML_GZIP_HARD_LIMIT_BYTES) {
      throw new Error(
        `[scale-budget] dist/index.html gzipped size (${String(distIndexHtmlGzipBytes)} B) exceeds 65 KB ceiling (${String(DIST_INDEX_HTML_GZIP_HARD_LIMIT_BYTES)} B). ` +
          "See .agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets.",
      );
    }
    if (expectedNonBundledHashes !== undefined) {
      assertHtmlEmbedsAllNonBundledHashes(
        indexHtmlBuf.toString("utf8"),
        "dist/index.html",
        expectedNonBundledHashes,
      );
      if (fs.existsSync(notFoundHtmlPath)) {
        assertHtmlEmbedsAllNonBundledHashes(
          fs.readFileSync(notFoundHtmlPath, "utf8"),
          "dist/404.html",
          expectedNonBundledHashes,
        );
      }
    }
    const expectedFontHash = expectedNonBundledHashes?.[REGISTERED_STATIC_URLS.sblHebrewFont];
    if (expectedFontHash !== undefined && fs.existsSync(assetsDir)) {
      const expectedFontUrl = formatVersionedUrl(
        REGISTERED_STATIC_URLS.sblHebrewFont,
        expectedFontHash,
      );
      for (const cssName of fs.readdirSync(assetsDir).filter((n) => n.endsWith(".css"))) {
        const cssContent = fs.readFileSync(path.join(assetsDir, cssName), "utf8");
        if (
          cssContent.includes(REGISTERED_STATIC_URLS.sblHebrewFont) &&
          !cssContent.includes(expectedFontUrl)
        ) {
          throw new Error(
            `[url-hash-registry] dist/assets/${cssName} references unhashed ${REGISTERED_STATIC_URLS.sblHebrewFont} (expected ${expectedFontUrl} matching <link rel="preload">).`,
          );
        }
      }
    }
  }

  return { distAssetsBytes, distDataBytes, distIndexHtmlGzipBytes };
}
