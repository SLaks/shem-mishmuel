import {
  QueryClient,
  queryOptions,
  type DataTag,
  type QueryFunction,
} from "@tanstack/react-query";
import type {
  AuditEntry,
  CollectiveMotifsDocument,
  GraphDocument,
  Maamar,
  Manifest,
  SourcesDocument,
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

const DATA_MODULES = import.meta.glob("/data/**/*.json", { import: "default" });

export function normalizeDataPath(relPath: string): string {
  const clean = relPath.replace(/^\/+/, "");
  return `/${clean}`;
}

export function hasDataModule(relPath: string): boolean {
  return DATA_MODULES[normalizeDataPath(relPath)] !== undefined;
}

export async function loadData<T = unknown>(relPath: string): Promise<T> {
  const key = normalizeDataPath(relPath);
  const loader = DATA_MODULES[key];
  if (loader === undefined) {
    throw new Error(`Missing data module: ${key}`);
  }
  return (await loader()) as T;
}

export function getAllDataModuleLoaders(): readonly (() => Promise<unknown>)[] {
  return Object.values(DATA_MODULES);
}

export function getAllDataModulePaths(): readonly string[] {
  return Object.keys(DATA_MODULES);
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
    queryFn: () => loadData<Manifest>("data/manifest.json"),
  });
}

export function fetchToc(): Promise<TocDocument> {
  return queryClient.query({
    queryKey: queryKeys.toc,
    queryFn: () => loadData<TocDocument>("data/toc.json"),
  });
}

export function fetchTopics(): Promise<TopicsDocument> {
  return queryClient.query({
    queryKey: queryKeys.topics,
    queryFn: () => loadData<TopicsDocument>("data/indexes/topics.json"),
  });
}

export function fetchSources(): Promise<SourcesDocument> {
  return queryClient.query({
    queryKey: queryKeys.sources,
    queryFn: () => loadData<SourcesDocument>("data/indexes/sources.json"),
  });
}

export function fetchThemes(): Promise<ThemesDocument> {
  return queryClient.query({
    queryKey: queryKeys.themes,
    queryFn: () => loadData<ThemesDocument>("data/themes.json"),
  });
}

export function fetchGraph(path: string): Promise<GraphDocument> {
  return queryClient.query({
    queryKey: queryKeys.graph(path),
    queryFn: () => loadData<GraphDocument>(path),
  });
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
  path = "data/indexes/graph_topology.json",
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
  path = "data/indexes/kushya_index.json",
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.kushyaIndex>> {
  return queryOptions({
    queryKey: queryKeys.kushyaIndex(path),
    queryFn: () => loadData<T>(path),
  });
}

export function sourcesManifestQueryOptions<T = unknown>(
  path = "data/indexes/sources_manifest.json",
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
  path = "data/indexes/concordance_terms.json",
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.concordanceTerms>> {
  return queryOptions({
    queryKey: queryKeys.concordanceTerms(path),
    queryFn: () => loadData<T>(path),
  });
}

export function crossYearMatrixQueryOptions<T = unknown>(
  path = "data/indexes/cross_year_matrix.json",
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.crossYearMatrix>> {
  return queryOptions({
    queryKey: queryKeys.crossYearMatrix(path),
    queryFn: () => loadData<T>(path),
  });
}

export function biureiMusagimQueryOptions<T = unknown>(
  path = "data/indexes/biurei_musagim.json",
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.biureiMusagim>> {
  return queryOptions({
    queryKey: queryKeys.biureiMusagim(path),
    queryFn: () => loadData<T>(path),
  });
}

export function eraAndLineageQueryOptions<T = unknown>(
  path = "data/indexes/era_and_lineage.json",
): CorpusQueryOptions<T, ReturnType<typeof queryKeys.eraAndLineage>> {
  return queryOptions({
    queryKey: queryKeys.eraAndLineage(path),
    queryFn: () => loadData<T>(path),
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
    queryFn: () => loadData<SourcesDocument>("data/indexes/sources.json"),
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

export async function prefetchAllDataModules(): Promise<void> {
  const paths = getAllDataModulePaths();
  await Promise.all(
    paths.map((p) =>
      queryClient
        .query({
          queryKey: queryKeys.dataFile(p),
          queryFn: () => loadData(p),
        })
        .catch(() => undefined),
    ),
  );
}
