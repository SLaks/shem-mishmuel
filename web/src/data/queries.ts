import {
  QueryClient,
  queryOptions,
  type DataTag,
  type QueryFunction,
} from "@tanstack/react-query";
import {
  getEmbeddedDataUrlPaths,
  hasEmbeddedUrlHash,
  hashedFetch,
  resolveHashedUrl,
  setUrlHashesForTesting,
  tryGetEmbeddedUrlHash,
  VITE_FINGERPRINTED_ASSET_PATH_PATTERN,
  viteBundledAssetFetch,
} from "../../hashed-fetch.ts";
import { REGISTERED_STATIC_URLS } from "../../hashed-url-registry.ts";
import {
  isValidAssetManifestDoc,
  normalizeCorpusDataPath,
  sumPackBytes,
  type AssetManifestDoc,
} from "../lib/assetManifest.ts";
import type { SourcesManifestLookupDoc } from "../lib/sourceSnippetLookup.ts";
import type {
  AuditEntry,
  BlueprintMatchesDocument,
  CollectiveMotifsDocument,
  GraphDocument,
  GraphPillarName,
  GraphPillarShardDoc,
  GraphPillarsManifest,
  Maamar,
  Manifest,
  SourceCorpus,
  SourcesDocument,
  SugyaDossiersDocument,
  ThemesDocument,
  TocDocument,
  TocEntry,
  TopicsDocument,
  UnresolvedEntry,
} from "../types/corpus.ts";

export interface AuditShardIndexDoc {
  readonly files?: readonly string[];
  readonly shards?: Readonly<Record<string, unknown>>;
  readonly audits?: readonly AuditEntry[];
}

export interface UnresolvedDoc {
  readonly entries?: readonly UnresolvedEntry[];
}

export const OFFLINE_CACHE_NAME = "sm-sefer-v2";
const ASSET_MANIFEST_URL = REGISTERED_STATIC_URLS.assetManifest;

const OFFLINE_SHELL_STATIC_URLS: readonly string[] = [
  REGISTERED_STATIC_URLS.assetManifest,
  REGISTERED_STATIC_URLS.sblHebrewFont,
  REGISTERED_STATIC_URLS.siteWebmanifest,
  REGISTERED_STATIC_URLS.faviconSvg,
  REGISTERED_STATIC_URLS.faviconIco,
  REGISTERED_STATIC_URLS.icon192,
  REGISTERED_STATIC_URLS.icon512,
];

let assetManifestDoc: AssetManifestDoc | null = null;
let assetManifestLoaded = false;
let assetManifestPromise: Promise<AssetManifestDoc | null> | null = null;

export function normalizeDataPath(relPath: string): string {
  return normalizeCorpusDataPath(relPath);
}

export function getAssetManifest(): AssetManifestDoc | null {
  return assetManifestDoc;
}

/**
 * Test-only hook for hermetic unit tests without a browser DOM (`#sm-url-hashes`).
 * Seeds both `assetManifestDoc` (byte sizes) and `setUrlHashesForTesting()` (`sha256_8` lookup).
 */
export function setAssetManifestForTesting(
  doc: AssetManifestDoc | null,
  assetManifestHash = "a55e7000",
): void {
  assetManifestDoc = doc;
  assetManifestLoaded = doc !== null;
  assetManifestPromise = null;
  if (doc === null) {
    setUrlHashesForTesting(null);
    return;
  }
  const hashes: Record<string, string> = {
    [ASSET_MANIFEST_URL]: assetManifestHash,
  };
  for (const [filePath, entry] of Object.entries(doc.files)) {
    hashes[filePath] = entry.sha256_8;
  }
  setUrlHashesForTesting(hashes);
}

export async function ensureAssetManifestLoaded(): Promise<AssetManifestDoc | null> {
  if (assetManifestLoaded) {
    return assetManifestDoc;
  }
  if (assetManifestPromise !== null) {
    return assetManifestPromise;
  }
  assetManifestPromise = hashedFetch(ASSET_MANIFEST_URL)
    .then(async (res) => {
      if (!res.ok) {
        return null;
      }
      const raw: unknown = await res.json();
      if (isValidAssetManifestDoc(raw)) {
        assetManifestDoc = raw;
        assetManifestLoaded = true;
        return raw;
      }
      return null;
    })
    .catch(() => null)
    .finally(() => {
      assetManifestPromise = null;
    });
  return assetManifestPromise;
}

export function hasDataModule(relPath: string): boolean {
  const key = normalizeDataPath(relPath);
  if (key === ASSET_MANIFEST_URL) {
    return false;
  }
  if (hasEmbeddedUrlHash(key)) {
    return true;
  }
  if (assetManifestDoc !== null) {
    return assetManifestDoc.files[key] !== undefined;
  }
  return false;
}

async function fetchRawDataJson<T = unknown>(relPath: string): Promise<T> {
  const key = normalizeDataPath(relPath);
  if (!hasDataModule(key)) {
    throw new Error(`Missing data module: ${key}`);
  }
  const res = await hashedFetch(key);
  if (!res.ok) {
    throw new Error(`Failed to fetch data module ${key}: HTTP ${String(res.status)}`);
  }
  return (await res.json()) as T;
}

export async function loadData<T = unknown>(relPath: string): Promise<T> {
  return fetchRawDataJson<T>(relPath);
}

export function getAllDataModulePaths(): readonly string[] {
  const embedded = getEmbeddedDataUrlPaths();
  if (embedded.length > 0) {
    return embedded;
  }
  if (assetManifestDoc !== null) {
    return Object.keys(assetManifestDoc.files);
  }
  return [];
}

export function getAllDataModuleLoaders(): readonly (() => Promise<unknown>)[] {
  return getAllDataModulePaths().map((p) => () => loadData(p));
}

async function loadSourcesDocumentFromShards(
  manifestPath = "data/indexes/sources_manifest.json",
  shardPattern = "data/indexes/sources/{category}.json",
): Promise<SourcesDocument> {
  const manifestDoc = await fetchRawDataJson<
    SourcesManifestLookupDoc & { readonly schema_version?: string }
  >(manifestPath);
  const specs = (manifestDoc.corpora ?? [])
    .map((entry) => {
      const cid = (entry.corpus_id ?? entry.category ?? "").trim();
      const path =
        entry.shard_path ?? entry.path ?? shardPattern.replace("{category}", cid);
      return { cid, path };
    })
    .filter((s) => s.cid !== "" && hasDataModule(s.path));

  const shardDocs = await Promise.all(
    specs.map((s) => fetchRawDataJson<SourcesDocument>(s.path)),
  );
  const corpora: SourceCorpus[] = [];
  for (const doc of shardDocs) {
    corpora.push(...doc.corpora);
  }
  return {
    schema_version: manifestDoc.schema_version ?? "1.0.0",
    corpora,
  };
}

/** Bounded GC window (15 minutes) for heavy per-discourse / per-section / per-category shards at 68-section scale. */
export const SHARD_GC_TIME_MS = 15 * 60 * 1000;

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: Infinity,
      gcTime: Infinity,
      retry: false,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
    },
  },
});

export const queryKeys = {
  manifest: ["corpus", "manifest"] as const,
  toc: ["corpus", "toc"] as const,
  topics: ["corpus", "topics"] as const,
  sources: ["corpus", "sources"] as const,
  themes: ["corpus", "themes"] as const,
  graph: (path: string) => ["corpus", "graph", normalizeDataPath(path)] as const,
  graphPillarsManifest: (path = "data/indexes/graph_pillars/manifest.json") =>
    ["corpus", "graphPillarsManifest", normalizeDataPath(path)] as const,
  graphPillar: (pillar: GraphPillarName, path: string) =>
    ["corpus", "graphPillar", pillar, normalizeDataPath(path)] as const,
  graphTopology: (path = "data/indexes/graph_topology.json") =>
    ["corpus", "graphTopology", normalizeDataPath(path)] as const,
  graphDetails: (sectionId: string, path: string) =>
    ["corpus", "graphDetails", sectionId, normalizeDataPath(path)] as const,
  kushyaIndex: (path = "data/indexes/kushya_index.json") =>
    ["corpus", "kushyaIndex", normalizeDataPath(path)] as const,
  sourcesManifest: (path = "data/indexes/sources_manifest.json") =>
    ["corpus", "sourcesManifest", normalizeDataPath(path)] as const,
  sourcesShard: (category: string, path: string) =>
    ["corpus", "sourcesShard", category, normalizeDataPath(path)] as const,
  concordanceTerms: (path = "data/indexes/concordance_terms.json") =>
    ["corpus", "concordanceTerms", normalizeDataPath(path)] as const,
  crossYearMatrix: (path = "data/indexes/cross_year_matrix.json") =>
    ["corpus", "crossYearMatrix", normalizeDataPath(path)] as const,
  biureiMusagim: (path = "data/indexes/biurei_musagim.json") =>
    ["corpus", "biureiMusagim", normalizeDataPath(path)] as const,
  eraAndLineage: (path = "data/indexes/era_and_lineage.json") =>
    ["corpus", "eraAndLineage", normalizeDataPath(path)] as const,
  sugyaDossiers: (path = "data/indexes/sugya_dossiers.json") =>
    ["corpus", "sugyaDossiers", normalizeDataPath(path)] as const,
  blueprintMatches: (path = "data/indexes/blueprint_matches.json") =>
    ["corpus", "blueprintMatches", normalizeDataPath(path)] as const,
  collectiveMotifs: (path: string) =>
    ["corpus", "collectiveMotifs", normalizeDataPath(path)] as const,
  unresolved: (path: string) =>
    ["corpus", "unresolved", normalizeDataPath(path)] as const,
  auditShard: (path: string) =>
    ["corpus", "auditShard", normalizeDataPath(path)] as const,
  maamar: (maamarId: string, shardPath: string) =>
    ["corpus", "maamar", maamarId, normalizeDataPath(shardPath)] as const,
  dataFile: (relPath: string) =>
    ["corpus", "file", normalizeDataPath(relPath)] as const,
} as const;

export function fetchManifest(): Promise<Manifest> {
  return queryClient.query({
    queryKey: queryKeys.manifest,
    queryFn: () => fetchRawDataJson<Manifest>(REGISTERED_STATIC_URLS.corpusManifest),
  });
}

export function fetchToc(): Promise<TocDocument> {
  return queryClient.query({
    queryKey: queryKeys.toc,
    queryFn: () => loadData<TocDocument>(REGISTERED_STATIC_URLS.toc),
  });
}

export function fetchTopics(): Promise<TopicsDocument> {
  return queryClient.query({
    queryKey: queryKeys.topics,
    queryFn: () => loadData<TopicsDocument>(REGISTERED_STATIC_URLS.topics),
  });
}

export function fetchSources(): Promise<SourcesDocument> {
  return queryClient.query({
    queryKey: queryKeys.sources,
    queryFn: () => loadSourcesDocumentFromShards(),
  });
}

export function fetchThemes(): Promise<ThemesDocument> {
  return queryClient.query({
    queryKey: queryKeys.themes,
    queryFn: () => loadData<ThemesDocument>(REGISTERED_STATIC_URLS.themes),
  });
}

export function fetchGraph(path: string): Promise<GraphDocument> {
  return queryClient.query({
    queryKey: queryKeys.graph(path),
    queryFn: () => loadData<GraphDocument>(path),
  });
}

export const GRAPH_PILLAR_PATHS: Readonly<Record<GraphPillarName, string>> = {
  bridges: "data/indexes/graph_pillars/bridges.json",
  meshalim: "data/indexes/graph_pillars/meshalim.json",
  lineage: "data/indexes/graph_pillars/lineage.json",
  expounders: "data/indexes/graph_pillars/expounders.json",
  echoes: "data/indexes/graph_pillars/echoes.json",
};

export function graphPillarQueryOptions(
  pillar: GraphPillarName,
  path: string = GRAPH_PILLAR_PATHS[pillar],
): CorpusQueryOptions<GraphPillarShardDoc, ReturnType<typeof queryKeys.graphPillar>> {
  return queryOptions({
    queryKey: queryKeys.graphPillar(pillar, path),
    queryFn: () => loadData<GraphPillarShardDoc>(path),
    gcTime: SHARD_GC_TIME_MS,
  });
}

/**
 * Load lightweight core graph pillars (`bridges`, `meshalim`, `lineage`, `echoes`),
 * deferring the heavy `expounders.json` shard until `/topics/expounders` or a source popup opens.
 */
export async function fetchGraphCoreFromPillars(
  manifestPath = "data/indexes/graph_pillars/manifest.json",
): Promise<GraphDocument> {
  const manifestDoc = await queryClient.query({
    queryKey: queryKeys.graphPillarsManifest(manifestPath),
    queryFn: () => loadData<GraphPillarsManifest>(manifestPath),
  });
  const corePillars: readonly GraphPillarName[] = ["bridges", "meshalim", "lineage", "echoes"];
  const loaded = await Promise.all(
    corePillars.map(async (pillar) => {
      const ref = manifestDoc.pillars[pillar];
      const shardPath = ref?.path ?? GRAPH_PILLAR_PATHS[pillar];
      if (!hasDataModule(shardPath)) return null;
      return queryClient.query({
        queryKey: queryKeys.graphPillar(pillar, shardPath),
        queryFn: () => loadData<GraphPillarShardDoc>(shardPath),
        gcTime: SHARD_GC_TIME_MS,
      });
    }),
  );
  const [bridgesDoc, meshalimDoc, lineageDoc, echoesDoc] = loaded;
  return {
    ...(manifestDoc.schema_version !== undefined
      ? { schema_version: manifestDoc.schema_version }
      : {}),
    ...(manifestDoc.generated_at !== undefined
      ? { generated_at: manifestDoc.generated_at }
      : {}),
    ...(manifestDoc.stats !== undefined ? { stats: manifestDoc.stats } : {}),
    ...(bridgesDoc?.kushya_matrix !== undefined
      ? { kushya_matrix: bridgesDoc.kushya_matrix }
      : {}),
    ...(bridgesDoc?.halacha_bridge_graph !== undefined
      ? { halacha_bridge_graph: bridgesDoc.halacha_bridge_graph }
      : {}),
    ...(bridgesDoc?.rare_pair_bridges !== undefined
      ? { rare_pair_bridges: bridgesDoc.rare_pair_bridges }
      : {}),
    ...(bridgesDoc?.longitudinal_chains !== undefined
      ? { longitudinal_chains: bridgesDoc.longitudinal_chains }
      : {}),
    ...(meshalimDoc?.mashal_index !== undefined
      ? { mashal_index: meshalimDoc.mashal_index }
      : {}),
    ...(lineageDoc?.lineage_triads !== undefined
      ? { lineage_triads: lineageDoc.lineage_triads }
      : {}),
    ...(echoesDoc?.beit_abba_echoes !== undefined
      ? { beit_abba_echoes: echoesDoc.beit_abba_echoes }
      : {}),
  };
}

export function fetchCollectiveMotifs(
  path: string,
): Promise<CollectiveMotifsDocument> {
  return queryClient.query({
    queryKey: queryKeys.collectiveMotifs(path),
    queryFn: () => loadData<CollectiveMotifsDocument>(path),
  });
}

export function fetchUnresolved(path: string): Promise<UnresolvedDoc> {
  return queryClient.query({
    queryKey: queryKeys.unresolved(path),
    queryFn: () => loadData<UnresolvedDoc>(path),
  });
}

export function fetchAuditShard(path: string): Promise<AuditShardIndexDoc> {
  return queryClient.query({
    queryKey: queryKeys.auditShard(path),
    queryFn: () => loadData<AuditShardIndexDoc>(path),
    gcTime: SHARD_GC_TIME_MS,
  });
}

export interface CorpusQueryOptions<TData, TKey extends readonly unknown[]> {
  readonly queryKey: DataTag<TKey, TData, Error>;
  readonly queryFn?: QueryFunction<TData, TKey>;
}

export function maamarQueryOptions(
  maamarId: string,
  shardPath: string,
): CorpusQueryOptions<Maamar, ReturnType<typeof queryKeys.maamar>> {
  return queryOptions({
    queryKey: queryKeys.maamar(maamarId, shardPath),
    queryFn: () => loadData<Maamar>(shardPath),
    gcTime: SHARD_GC_TIME_MS,
  });
}

export function graphTopologyQueryOptions(
  path: string = REGISTERED_STATIC_URLS.graphTopology,
): CorpusQueryOptions<unknown, ReturnType<typeof queryKeys.graphTopology>> {
  return queryOptions({
    queryKey: queryKeys.graphTopology(path),
    queryFn: () => loadData(path),
  });
}

export function graphDetailsQueryOptions(
  sectionId: string,
  path: string,
): CorpusQueryOptions<GraphDocument, ReturnType<typeof queryKeys.graphDetails>> {
  return queryOptions({
    queryKey: queryKeys.graphDetails(sectionId, path),
    queryFn: () => loadData<GraphDocument>(path),
    gcTime: SHARD_GC_TIME_MS,
  });
}

export function kushyaIndexQueryOptions<T = unknown>(
  path: string = REGISTERED_STATIC_URLS.kushyaIndex,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.kushyaIndex>> {
  return queryOptions({
    queryKey: queryKeys.kushyaIndex(path),
    queryFn: () => loadData<T>(path),
  });
}

export function sourcesManifestQueryOptions<T = unknown>(
  path: string = REGISTERED_STATIC_URLS.sourcesManifest,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.sourcesManifest>> {
  return queryOptions({
    queryKey: queryKeys.sourcesManifest(path),
    queryFn: () => loadData<T>(path),
  });
}

export function sourcesShardQueryOptions<T = unknown>(
  category: string,
  path: string,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.sourcesShard>> {
  return queryOptions({
    queryKey: queryKeys.sourcesShard(category, path),
    queryFn: () => loadData<T>(path),
    gcTime: SHARD_GC_TIME_MS,
  });
}

export function concordanceTermsQueryOptions<T = unknown>(
  path: string = REGISTERED_STATIC_URLS.concordanceTerms,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.concordanceTerms>> {
  return queryOptions({
    queryKey: queryKeys.concordanceTerms(path),
    queryFn: () => loadData<T>(path),
  });
}

export function crossYearMatrixQueryOptions<T = unknown>(
  path: string = REGISTERED_STATIC_URLS.crossYearMatrix,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.crossYearMatrix>> {
  return queryOptions({
    queryKey: queryKeys.crossYearMatrix(path),
    queryFn: () => loadData<T>(path),
  });
}

export function biureiMusagimQueryOptions<T = unknown>(
  path: string = REGISTERED_STATIC_URLS.biureiMusagim,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.biureiMusagim>> {
  return queryOptions({
    queryKey: queryKeys.biureiMusagim(path),
    queryFn: () => loadData<T>(path),
  });
}

export function eraAndLineageQueryOptions<T = unknown>(
  path: string = REGISTERED_STATIC_URLS.eraAndLineage,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.eraAndLineage>> {
  return queryOptions({
    queryKey: queryKeys.eraAndLineage(path),
    queryFn: () => loadData<T>(path),
  });
}

export function sugyaDossiersQueryOptions(
  path = "data/indexes/sugya_dossiers.json",
): CorpusQueryOptions<SugyaDossiersDocument, ReturnType<typeof queryKeys.sugyaDossiers>> {
  return queryOptions({
    queryKey: queryKeys.sugyaDossiers(path),
    queryFn: () => loadData<SugyaDossiersDocument>(path),
  });
}

export function blueprintMatchesQueryOptions(
  path = "data/indexes/blueprint_matches.json",
): CorpusQueryOptions<BlueprintMatchesDocument, ReturnType<typeof queryKeys.blueprintMatches>> {
  return queryOptions({
    queryKey: queryKeys.blueprintMatches(path),
    queryFn: () => loadData<BlueprintMatchesDocument>(path),
  });
}

export function collectiveMotifsQueryOptions<T = CollectiveMotifsDocument>(
  path: string,
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.collectiveMotifs>> {
  return queryOptions({
    queryKey: queryKeys.collectiveMotifs(path),
    queryFn: () => loadData<T>(path),
  });
}

export function sourcesIndexQueryOptions(): CorpusQueryOptions<
  SourcesDocument,
  typeof queryKeys.sources
> {
  return queryOptions({
    queryKey: queryKeys.sources,
    queryFn: () => loadSourcesDocumentFromShards(),
  });
}

export function fetchMaamar(maamarId: string, shardPath: string): Promise<Maamar> {
  return queryClient.query(maamarQueryOptions(maamarId, shardPath));
}

export function prefetchMaamar(maamarId: string, shardPath: string): void {
  void fetchMaamar(maamarId, shardPath).catch(() => undefined);
}

export interface PrefetchMaamarimOptions {
  readonly concurrency?: number;
  readonly existingCache?: Readonly<Record<string, Maamar>>;
  readonly isAborted?: () => boolean;
  readonly onLoaded?: (maamarId: string, doc: Maamar) => void;
  readonly onProgress?: (done: number, total: number) => void;
}

export async function prefetchAllMaamarim(
  entries: readonly TocEntry[],
  options: PrefetchMaamarimOptions = {},
): Promise<void> {
  const {
    concurrency = 12,
    existingCache,
    isAborted,
    onLoaded,
    onProgress,
  } = options;
  const missing =
    existingCache !== undefined
      ? entries.filter((e) => existingCache[e.maamar_id] === undefined)
      : entries;
  const total = missing.length;
  if (total === 0) return;

  let done = 0;
  let idx = 0;
  onProgress?.(0, total);

  const worker = async (): Promise<void> => {
    while (idx < total && isAborted?.() !== true) {
      const entry = missing[idx];
      idx += 1;
      if (entry === undefined) continue;
      const doc = await fetchMaamar(entry.maamar_id, entry.shard_path);
      if (isAborted?.() === true) return;
      onLoaded?.(entry.maamar_id, doc);
      done += 1;
      onProgress?.(done, total);
    }
  };

  await Promise.all(
    Array.from({ length: Math.min(concurrency, total) }, () => worker()),
  );
}

export interface OfflineStreamResult {
  readonly ok: boolean;
  readonly cachedCount: number;
  readonly totalCount: number;
  readonly quotaExceeded?: boolean;
  readonly neededBytes?: number;
  readonly availableBytes?: number;
}

export interface StreamOfflineOptions {
  readonly concurrency?: number;
  readonly onProgress?: (done: number, total: number) => void;
}

/**
 * Stream static `/data/...` JSON assets directly into Service Worker `CacheStorage`
 * without parsing or retaining 1,000+ discourse objects inside TanStack Query's JS heap.
 */
export async function streamPathsToOfflineCache(
  paths: readonly string[],
  options: StreamOfflineOptions = {},
): Promise<OfflineStreamResult> {
  const { concurrency = 10, onProgress } = options;
  await ensureAssetManifestLoaded();

  const total = paths.length;
  if (total === 0) {
    return { ok: true, cachedCount: 0, totalCount: 0 };
  }

  const neededBytes = sumPackBytes(paths, assetManifestDoc);
  const storageMgr =
    typeof navigator !== "undefined"
      ? (navigator as Partial<Pick<Navigator, "storage">>).storage
      : undefined;
  if (neededBytes > 0 && typeof storageMgr?.estimate === "function") {
    try {
      const est = await storageMgr.estimate();
      if (
        typeof est.quota === "number" &&
        typeof est.usage === "number" &&
        est.quota > 0
      ) {
        const availableBytes = Math.max(0, est.quota - est.usage);
        // Require a small 4 MB safety margin so CacheStorage writes do not fail mid-pack
        if (availableBytes < neededBytes + 4 * 1024 * 1024) {
          return {
            ok: false,
            cachedCount: 0,
            totalCount: total,
            quotaExceeded: true,
            neededBytes,
            availableBytes,
          };
        }
      }
    } catch {
      // Proceed if storage estimation is restricted in privacy modes
    }
  }

  const cache =
    typeof caches !== "undefined"
      ? await caches.open(OFFLINE_CACHE_NAME).catch(() => null)
      : null;

  const cachedVersionedUrls = new Set<string>();
  const requestsByPathname = new Map<string, Request[]>();
  if (cache !== null) {
    try {
      const existingKeys = await cache.keys();
      for (const reqKey of existingKeys) {
        try {
          const parsed = new URL(reqKey.url);
          cachedVersionedUrls.add(`${parsed.pathname}${parsed.search}`);
          const bucket = requestsByPathname.get(parsed.pathname);
          if (bucket !== undefined) {
            bucket.push(reqKey);
          } else {
            requestsByPathname.set(parsed.pathname, [reqKey]);
          }
        } catch {
          // Ignore malformed Request key URL
        }
      }
    } catch {
      // Fall back to cache.match on individual entries if cache.keys fails
    }
  }

  let done = 0;
  let cachedCount = 0;
  let idx = 0;
  onProgress?.(0, total);

  const worker = async (): Promise<void> => {
    while (idx < total) {
      const relPath = paths[idx];
      idx += 1;
      if (relPath === undefined || relPath === "") continue;
      try {
        const versionedUrl = resolveHashedUrl(relPath);
        if (cache !== null) {
          const alreadyIndexed = cachedVersionedUrls.has(versionedUrl);
          const hit = alreadyIndexed ? true : (await cache.match(versionedUrl)) !== undefined;
          if (hit) {
            cachedCount += 1;
          } else {
            const res = await hashedFetch(relPath);
            if (res.ok) {
              await cache.put(versionedUrl, res);
              cachedVersionedUrls.add(versionedUrl);
              const normTargetPath = versionedUrl.split("?", 1)[0] ?? "";
              if (normTargetPath.startsWith("/data/")) {
                const samePathReqs = requestsByPathname.get(normTargetPath);
                if (samePathReqs !== undefined && samePathReqs.length > 0) {
                  requestsByPathname.delete(normTargetPath);
                  await Promise.all(
                    samePathReqs
                      .filter((reqKey) => {
                        try {
                          const parsed = new URL(reqKey.url);
                          return `${parsed.pathname}${parsed.search}` !== versionedUrl;
                        } catch {
                          return false;
                        }
                      })
                      .map((staleReq) => cache.delete(staleReq)),
                  );
                }
              }
              cachedCount += 1;
            }
          }
        } else {
          const res = await hashedFetch(relPath);
          if (res.ok) {
            await res.arrayBuffer();
            cachedCount += 1;
          }
        }
      } catch {
        // Ignore individual offline fetch failure
      }
      done += 1;
      onProgress?.(done, total);
    }
  };

  await Promise.all(
    Array.from({ length: Math.min(concurrency, total) }, () => worker()),
  );

  // Also ensure active hashed non-bundled shell assets & Rollup-fingerprinted `/assets/*` bundles are cached
  if (typeof window !== "undefined") {
    const nonBundledToWarm = OFFLINE_SHELL_STATIC_URLS.filter(
      (p) => tryGetEmbeddedUrlHash(p) !== null,
    );
    await Promise.all(
      nonBundledToWarm.map(async (shellPath) => {
        try {
          const versionedUrl = resolveHashedUrl(shellPath);
          if (cache !== null) {
            const existing = await cache.match(versionedUrl);
            if (existing === undefined) {
              const res = await hashedFetch(shellPath);
              if (res.ok) {
                await cache.put(versionedUrl, res);
              }
            }
          } else {
            await hashedFetch(shellPath);
          }
        } catch {
          // Ignore shell asset cache failure
        }
      }),
    );

    const bundledAssetUrls = new Set<string>();
    if (typeof performance !== "undefined" && typeof performance.getEntriesByType === "function") {
      for (const entry of performance.getEntriesByType("resource")) {
        try {
          const parsed = new URL(entry.name);
          if (
            parsed.origin === window.location.origin &&
            VITE_FINGERPRINTED_ASSET_PATH_PATTERN.test(parsed.pathname)
          ) {
            bundledAssetUrls.add(entry.name);
          }
        } catch {
          // Ignore non-URL resource timing entries
        }
      }
    }
    await Promise.all(
      [...bundledAssetUrls].map(async (u) => {
        try {
          if (cache !== null) {
            const existing = await cache.match(u);
            if (existing === undefined) {
              const res = await viteBundledAssetFetch(u);
              if (res.ok) {
                await cache.put(u, res);
              }
            }
          } else {
            await viteBundledAssetFetch(u);
          }
        } catch {
          // Ignore shell asset cache failure
        }
      }),
    );
  }

  return { ok: true, cachedCount, totalCount: total };
}

export async function prefetchAllDataModules(): Promise<void> {
  const paths = getAllDataModulePaths();
  await streamPathsToOfflineCache(paths);
}
