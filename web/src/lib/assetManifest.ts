/**
 * Pure, zero-DOM helpers for `/data/asset_manifest.json` path normalization,
 * content-hash cache-busting URLs, and tiered offline CacheStorage pack selection.
 */

export interface AssetManifestFileEntry {
  readonly sha256_8: string;
  readonly size_bytes: number;
}

export interface AssetManifestDoc {
  readonly schema_version: string;
  readonly generated_at: string;
  readonly total_files: number;
  readonly total_bytes: number;
  readonly files: Readonly<Record<string, AssetManifestFileEntry>>;
}

export type OfflinePackScope = "indexes" | "section" | "full";

export function normalizeCorpusDataPath(relPath: string): string {
  const clean = relPath.trim().replace(/^\/+/, "");
  return `/${clean}`;
}

export function isValidAssetManifestDoc(raw: unknown): raw is AssetManifestDoc {
  if (typeof raw !== "object" || raw === null) return false;
  const rec = raw as Record<string, unknown>;
  return (
    typeof rec["schema_version"] === "string" &&
    typeof rec["total_files"] === "number" &&
    typeof rec["total_bytes"] === "number" &&
    typeof rec["files"] === "object" &&
    rec["files"] !== null
  );
}

export function buildVersionedDataUrl(
  relPath: string,
  manifest: AssetManifestDoc | null,
): string {
  const key = normalizeCorpusDataPath(relPath);
  const entry = manifest?.files[key];
  if (entry !== undefined && entry.sha256_8 !== "") {
    return `${key}?v=${entry.sha256_8}`;
  }
  return key;
}

function isCoreIndexPath(normPath: string): boolean {
  if (
    normPath === "/data/manifest.json" ||
    normPath === "/data/toc.json" ||
    normPath === "/data/themes.json" ||
    normPath === "/data/unresolved_sources.json" ||
    normPath === "/data/audits/index.json" ||
    normPath === "/data/audits/global.json"
  ) {
    return true;
  }
  return normPath.startsWith("/data/indexes/");
}

function isSectionScopedPath(normPath: string, sectionId: string): boolean {
  if (normPath.startsWith(`/data/maamarim/${sectionId}/`)) {
    return true;
  }
  return (
    normPath === `/data/audits/${sectionId}.json` ||
    normPath === `/data/audits/mem-${sectionId}.json` ||
    normPath === `/data/audits/sham-${sectionId}.json`
  );
}

/**
 * Partition available `/data/...` asset paths into tiered offline packs:
 * - `"indexes"`: core manifest, ToC, themes, unresolved catalog, and sharded indexes
 * - `"section"`: `"indexes"` plus all discourses and audit shards of `sectionId`
 * - `"full"`: every reader-facing corpus file in `allPaths`
 */
export function selectOfflinePackPaths(
  allPaths: readonly string[],
  scope: OfflinePackScope,
  sectionId: string | null,
): readonly string[] {
  const normalized = allPaths.map((p) => normalizeCorpusDataPath(p));
  if (scope === "full") {
    return normalized;
  }
  const cleanSec = (sectionId ?? "").trim();
  return normalized.filter((p) => {
    if (isCoreIndexPath(p)) return true;
    if (scope === "section" && cleanSec !== "" && isSectionScopedPath(p, cleanSec)) {
      return true;
    }
    return false;
  });
}

export function sumPackBytes(
  paths: readonly string[],
  manifest: AssetManifestDoc | null,
): number {
  if (manifest === null) return 0;
  let total = 0;
  for (const p of paths) {
    const entry = manifest.files[normalizeCorpusDataPath(p)];
    if (entry !== undefined) {
      total += entry.size_bytes;
    }
  }
  return total;
}

export function formatByteSizeUi(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "";
  const mb = bytes / (1024 * 1024);
  if (mb >= 1) {
    return `${mb.toFixed(1)} MB`;
  }
  const kb = Math.max(1, Math.round(bytes / 1024));
  return `${String(kb)} KB`;
}
