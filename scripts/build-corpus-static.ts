import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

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
]);

export const DIST_ASSETS_HARD_LIMIT_BYTES = 5_000_000;
export const DIST_DATA_HARD_LIMIT_BYTES = 800_000_000;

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

function sha256Hex8(buf: Buffer): string {
  return crypto.createHash("sha256").update(buf).digest("hex").slice(0, 8);
}

function walkJsonFiles(rootDataDir: string): string[] {
  if (!fs.existsSync(rootDataDir)) {
    return [];
  }
  const entries = fs.readdirSync(rootDataDir, { recursive: true, withFileTypes: true });
  const out: string[] = [];
  for (const ent of entries) {
    if (ent.isFile() && ent.name.endsWith(".json")) {
      out.push(path.join(ent.parentPath, ent.name));
    }
  }
  out.sort();
  return out;
}

function toWebDataKey(rootDataDir: string, absFile: string): string {
  const rel = path.relative(rootDataDir, absFile).split(path.sep).join("/");
  return `/data/${rel}`;
}

export function isExcludedWebDataPath(webPath: string): boolean {
  return EXCLUDED_WEB_DATA_PATHS.has(webPath);
}

/**
 * Fast mtime-cached `/data/asset_manifest.json` synthesizer for `vite` dev server & Playwright E2E.
 */
export function buildDevAssetManifest(rootDataDir: string): BuiltAssetManifest {
  const absFiles = walkJsonFiles(rootDataDir);
  const files: Record<string, BuiltAssetFileEntry> = {};
  let totalBytes = 0;
  let totalFiles = 0;

  for (const absFile of absFiles) {
    const webKey = toWebDataKey(rootDataDir, absFile);
    if (isExcludedWebDataPath(webKey)) {
      continue;
    }
    const st = fs.statSync(absFile);
    const prev = devHashCache.get(absFile);
    let entry: BuiltAssetFileEntry;
    if (prev?.mtimeMs === st.mtimeMs && prev.size === st.size) {
      entry = prev.entry;
    } else {
      const raw = fs.readFileSync(absFile);
      entry = {
        sha256_8: sha256Hex8(raw),
        size_bytes: st.size,
      };
      devHashCache.set(absFile, { mtimeMs: st.mtimeMs, size: st.size, entry });
    }
    files[webKey] = entry;
    totalBytes += entry.size_bytes;
    totalFiles += 1;
  }

  return {
    schema_version: "1.0.0",
    generated_at: new Date().toISOString(),
    total_files: totalFiles,
    total_bytes: totalBytes,
    files,
  };
}

/**
 * Emit minified reader-facing JSON files into `dist/data/**` and write `dist/data/asset_manifest.json`.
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

  for (const absFile of absFiles) {
    const webKey = toWebDataKey(rootDataDir, absFile);
    if (isExcludedWebDataPath(webKey)) {
      continue;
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
    generated_at: new Date().toISOString(),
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
 * Hard build-time scale guard preventing `import.meta.glob("/data/...")` regressions or Pages artifact overflow.
 */
export function assertDistScaleBudgets(distDir: string): {
  readonly distAssetsBytes: number;
  readonly distDataBytes: number;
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

  return { distAssetsBytes, distDataBytes };
}
