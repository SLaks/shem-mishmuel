/**
 * Shared two-tier lazy `SourceLocus` lookup hook:
 *   1. Loads lightweight `sources_manifest.json` (`~5 KB`) to resolve the targeted
 *      category shard (`data/indexes/sources/{category}.json`),
 *   2. Falls back cleanly to `sourcesIndexQueryOptions()` (`loadSourcesDocumentFromShards()`,
 *      assembling all category shards without monolithic `sources.json`) only when the
 *      ref cannot be mapped to a single category shard.
 *
 * Used by both `EntitySnippetPopup` and `GraphNodeView` so neither component
 * duplicates the manifest -> targeted-shard -> multi-shard waterfall.
 */

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import {
  lookupSourceLocus,
  resolveSourceShardForRef,
  type SourcesManifestLookupDoc,
} from "../lib/sourceSnippetLookup.ts";
import type { SourceLocus, SourcesDocument } from "../types/corpus.ts";
import {
  hasDataModule,
  sourcesIndexQueryOptions,
  sourcesManifestQueryOptions,
  sourcesShardQueryOptions,
} from "./queries.ts";

const DEFAULT_SOURCES_MANIFEST_PATH = "data/indexes/sources_manifest.json";

export interface LazySourceLocusResult {
  readonly locus: SourceLocus | undefined;
  readonly isLoading: boolean;
}

export function useLazySourceLocus(
  sefariaRef: string | undefined,
  enabled: boolean,
): LazySourceLocusResult {
  const cleanRef = (sefariaRef ?? "").trim();
  const hasManifest = hasDataModule(DEFAULT_SOURCES_MANIFEST_PATH);
  const shouldFetch = enabled && cleanRef !== "" && hasManifest;

  const { data: sourcesManifestDoc, isLoading: manifestLoading } = useQuery({
    ...sourcesManifestQueryOptions<SourcesManifestLookupDoc>(DEFAULT_SOURCES_MANIFEST_PATH),
    enabled: shouldFetch,
  });

  const targetedShard = useMemo(
    () => (shouldFetch ? resolveSourceShardForRef(sourcesManifestDoc, cleanRef) : null),
    [cleanRef, shouldFetch, sourcesManifestDoc],
  );

  const canLoadTargetedShard =
    targetedShard !== null && hasDataModule(targetedShard.shardPath);

  const { data: targetedSourcesDoc, isLoading: targetedShardLoading } = useQuery({
    ...sourcesShardQueryOptions<SourcesDocument>(
      targetedShard?.corpusId ?? "none",
      targetedShard?.shardPath ?? "none",
    ),
    enabled: shouldFetch && canLoadTargetedShard,
  });

  const { data: fallbackSourcesDoc, isLoading: fallbackSourcesLoading } = useQuery({
    ...sourcesIndexQueryOptions(),
    enabled:
      shouldFetch &&
      sourcesManifestDoc !== undefined &&
      !canLoadTargetedShard,
  });

  const sourcesDoc = targetedSourcesDoc ?? fallbackSourcesDoc;
  const locus = useMemo(
    () => (shouldFetch ? lookupSourceLocus(sourcesDoc, cleanRef) : undefined),
    [cleanRef, shouldFetch, sourcesDoc],
  );

  return {
    locus,
    isLoading:
      shouldFetch && (manifestLoading || targetedShardLoading || fallbackSourcesLoading),
  };
}
