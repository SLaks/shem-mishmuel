/**
 * Pure, zero-DOM canonical source snippet lookup helpers over `SourcesDocument`.
 * Uses a `WeakMap` index so lookups across all loci stay O(1) without mutating
 * TanStack Query cache entries.
 */

import type { SourceLocus, SourcesDocument } from "../types/corpus.ts";

const locusMapCache = new WeakMap<SourcesDocument, ReadonlyMap<string, SourceLocus>>();

function normalizeRefKey(raw: string): string {
  return raw.trim().replace(/\s+/g, " ");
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
