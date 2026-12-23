/**
 * Pure, zero-DOM canonical source snippet lookup helpers over `SourcesDocument`
 * and `sources_manifest.json` category-shard routing.
 * Uses `WeakMap` indexes so lookups across all loci stay O(1) without mutating
 * TanStack Query cache entries.
 */

import type { SourceLocus, SourcesDocument } from "../types/corpus.ts";

export interface SourcesManifestBookLookup {
  readonly book_slug: string;
  readonly title_he?: string;
}

export interface SourcesManifestCorpusLookup {
  readonly corpus_id?: string;
  readonly category?: string;
  readonly shard_path?: string;
  readonly path?: string;
  readonly books?: readonly SourcesManifestBookLookup[];
}

export interface SourcesManifestLookupDoc {
  readonly corpora?: readonly SourcesManifestCorpusLookup[];
}

export interface ResolvedSourceShardTarget {
  readonly corpusId: string;
  readonly shardPath: string;
}

const locusMapCache = new WeakMap<SourcesDocument, ReadonlyMap<string, SourceLocus>>();
const bookSlugShardCache = new WeakMap<
  SourcesManifestLookupDoc,
  ReadonlyMap<string, ResolvedSourceShardTarget | null>
>();

function normalizeRefKey(raw: string): string {
  return raw.trim().replace(/\s+/g, " ");
}

function slugifyRefPrefix(rawPrefix: string): string {
  return rawPrefix
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

function buildBookSlugShardMap(
  manifestDoc: SourcesManifestLookupDoc,
  shardPattern: string,
): ReadonlyMap<string, ResolvedSourceShardTarget | null> {
  const cached = bookSlugShardCache.get(manifestDoc);
  if (cached !== undefined) return cached;

  const map = new Map<string, ResolvedSourceShardTarget | null>();
  for (const corp of manifestDoc.corpora ?? []) {
    const corpusId = (corp.corpus_id ?? corp.category ?? "").trim();
    if (corpusId === "") continue;
    const shardPath =
      corp.shard_path ?? corp.path ?? shardPattern.replace("{category}", corpusId);
    const target: ResolvedSourceShardTarget = { corpusId, shardPath };
    for (const bk of corp.books ?? []) {
      const slug = bk.book_slug.trim().toLowerCase();
      if (slug === "") continue;
      const existing = map.get(slug);
      if (existing === undefined) {
        map.set(slug, target);
      } else if (existing !== null && existing.corpusId !== corpusId) {
        // Ambiguous book_slug shared across multiple corpora: force fallback
        map.set(slug, null);
      }
    }
  }
  bookSlugShardCache.set(manifestDoc, map);
  return map;
}

/**
 * Resolve the single `data/indexes/sources/<category>.json` shard containing `sefariaRef`
 * using `sources_manifest.json`'s `books[].book_slug` directory, or `null` if unknown/ambiguous.
 */
export function resolveSourceShardForRef(
  manifestDoc: SourcesManifestLookupDoc | null | undefined,
  sefariaRef: string | undefined,
  shardPattern = "data/indexes/sources/{category}.json",
): ResolvedSourceShardTarget | null {
  if (manifestDoc === null || manifestDoc === undefined || sefariaRef === undefined) {
    return null;
  }
  const cleaned = normalizeRefKey(sefariaRef);
  if (cleaned === "") return null;

  const slugMap = buildBookSlugShardMap(manifestDoc, shardPattern);
  // Strip trailing chapter/daf/verse locators (`Genesis 37:2` -> `Genesis`, `Shabbat 21b:1` -> `Shabbat`)
  const withoutLocators = cleaned.replace(/\s+\d+[ab]?(?:[:.,-]\d+[ab]?)*$/i, "").trim();
  const candidates: string[] = [slugifyRefPrefix(withoutLocators)];
  const commaIdx = withoutLocators.indexOf(",");
  if (commaIdx > 0) {
    candidates.push(slugifyRefPrefix(withoutLocators.slice(0, commaIdx)));
  }

  for (const cand of candidates) {
    if (cand === "") continue;
    const exact = slugMap.get(cand);
    if (exact !== undefined) {
      return exact;
    }
  }
  return null;
}

/**
 * Build (or retrieve cached) `sefaria_ref -> SourceLocus` map for a `SourcesDocument`.
 */
export function buildSourcesLocusMap(
  doc: SourcesDocument | null | undefined,
): ReadonlyMap<string, SourceLocus> {
  if (doc === null || doc === undefined) {
    return new Map<string, SourceLocus>();
  }
  const cached = locusMapCache.get(doc);
  if (cached !== undefined) return cached;

  const map = new Map<string, SourceLocus>();
  for (const corp of doc.corpora) {
    for (const book of corp.books) {
      for (const locus of book.loci) {
        const key = normalizeRefKey(locus.sefaria_ref);
        if (key === "") continue;
        const prev = map.get(key);
        if (
          prev === undefined ||
          (!(prev.canonical_snippet_he ?? "").trim() &&
            Boolean((locus.canonical_snippet_he ?? "").trim()))
        ) {
          map.set(key, locus);
        }
      }
    }
  }
  locusMapCache.set(doc, map);
  return map;
}

/**
 * Resolve a `SourceLocus` by exact `sefaria_ref`, falling back to parent verse/segment
 * ref (stripping trailing `:N` segments) if the exact pinpoint is absent.
 */
export function lookupSourceLocus(
  doc: SourcesDocument | null | undefined,
  sefariaRef: string | undefined,
): SourceLocus | undefined {
  if (doc === null || doc === undefined || sefariaRef === undefined) return undefined;
  const cleaned = normalizeRefKey(sefariaRef);
  if (cleaned === "") return undefined;

  const map = buildSourcesLocusMap(doc);
  const exact = map.get(cleaned);
  if (exact !== undefined) return exact;

  let candidate = cleaned;
  for (let i = 0; i < 2; i += 1) {
    const colonIdx = candidate.lastIndexOf(":");
    if (colonIdx <= 0) break;
    candidate = candidate.slice(0, colonIdx).trim();
    const hit = map.get(candidate);
    if (hit !== undefined) return hit;
  }
  return undefined;
}

/**
 * Convenience helper returning just the non-empty canonical snippet string for a ref.
 */
export function lookupSourceSnippet(
  doc: SourcesDocument | null | undefined,
  sefariaRef: string | undefined,
): string | undefined {
  const snippet = (lookupSourceLocus(doc, sefariaRef)?.canonical_snippet_he ?? "").trim();
  return snippet !== "" ? snippet : undefined;
}
