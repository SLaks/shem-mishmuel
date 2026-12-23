import fs from "node:fs";
import path from "node:path";
import type {
  AuditEntry,
  Citation,
  GraphDocument,
  Maamar,
  Manifest,
  SourcesDocument,
  ThemeItem,
  ThemesDocument,
  TocDocument,
  TocEntry,
  TopicsDocument,
  UnresolvedEntry,
} from "../../web/src/types/corpus.ts";

const ROOT_DIR = path.resolve(import.meta.dirname, "../..");

export interface AuditsShardEnvelope {
  readonly schema_version?: string;
  readonly audits?: readonly AuditEntry[];
  readonly files?: readonly string[];
}

export interface UnresolvedSourcesDocument {
  readonly schema_version?: string;
  readonly entries?: readonly UnresolvedEntry[];
}

function readJson(relPath: string): unknown {
  return JSON.parse(fs.readFileSync(path.join(ROOT_DIR, relPath), "utf-8")) as unknown;
}

export const manifest: Manifest = readJson("data/manifest.json") as Manifest;
export const toc: TocDocument = readJson("data/toc.json") as TocDocument;
export const themes: ThemesDocument = readJson("data/themes.json") as ThemesDocument;
export const topics: TopicsDocument = readJson("data/indexes/topics.json") as TopicsDocument;
export const sources: SourcesDocument = readJson("data/indexes/sources.json") as SourcesDocument;
export const graph: GraphDocument = readJson("data/indexes/graph.json") as GraphDocument;

const rawAuditsEntry = readJson(manifest.entrypoints.audits) as AuditsShardEnvelope;
export const auditsDoc: {
  readonly schema_version: string;
  readonly audits: readonly AuditEntry[];
} = Array.isArray(rawAuditsEntry.audits)
  ? {
      schema_version: rawAuditsEntry.schema_version ?? "1.0.0",
      audits: rawAuditsEntry.audits,
    }
  : {
      schema_version: rawAuditsEntry.schema_version ?? "1.0.0",
      audits: (rawAuditsEntry.files ?? []).flatMap(
        (rel) => (readJson(rel) as AuditsShardEnvelope).audits ?? [],
      ),
    };

export const unresolvedDoc: UnresolvedSourcesDocument = readJson(
  manifest.entrypoints.unresolved_sources,
) as UnresolvedSourcesDocument;

export const flatToc: TocEntry[] = [];
export const tocById: Record<string, TocEntry> = {};

for (const vol of toc.volumes) {
  for (const sec of vol.sections) {
    for (const yr of sec.years) {
      for (const m of yr.maamarim) {
        const enriched: TocEntry = {
          ...m,
          volume_title_he: vol.title_he,
          section_id: sec.section_id,
          section_title_he: sec.title_he,
          year_he: yr.year_he,
          year_numeric: yr.year_numeric,
          ...(yr.historical_era !== undefined ? { historical_era: yr.historical_era } : {}),
          ...(yr.era_label_he !== undefined ? { era_label_he: yr.era_label_he } : {}),
        };
        flatToc.push(enriched);
        tocById[m.maamar_id] = enriched;
      }
    }
  }
}

export function loadMaamar(maamarId: string): Maamar {
  const entry = tocById[maamarId];
  if (!entry) throw new Error(`Unknown maamar_id in toc.json: ${maamarId}`);
  return readJson(entry.shard_path) as Maamar;
}

function findMaamarIdWithCitation(
  predicate: (cit: Citation) => boolean,
  fallbackId: string,
): string {
  for (const entry of flatToc) {
    const doc = readJson(entry.shard_path) as Maamar;
    if ((doc.citations ?? []).some(predicate)) {
      return entry.maamar_id;
    }
  }
  return fallbackId;
}

const firstTocEntry = flatToc[0];
const secondTocEntry = flatToc[1];
if (!firstTocEntry || !secondTocEntry) {
  throw new Error("Expected at least 2 discourses in data/toc.json");
}

export const FIRST_MAAMAR_ID: string = firstTocEntry.maamar_id; // vayeshev-5671-01
export const SECOND_MAAMAR_ID: string = secondTocEntry.maamar_id; // vayeshev-5671-02
export const RICH_MAAMAR_ID = "vayeshev-5680-01";
export const EXT_PROVIDER_MAAMAR_ID: string = findMaamarIdWithCitation(
  (c) =>
    c.source_provider === "otzaria" &&
    Boolean(c.source_url) &&
    Boolean((c.source_license || "").trim() || (c.source_version_title || "").trim()),
  "vayeshev-5671-04",
);
export const VAGUE_ATTR_MAAMAR_ID: string = findMaamarIdWithCitation(
  (c) => Boolean((c.attribution_note_he || "").trim()),
  "vayeshev-5672-01",
);

const vs = manifest.verification_summary;
export const MANIFEST_TOTAL_MAAMARIM: number = vs.total_maamarim;
export const MANIFEST_TOTAL_VERIFIED_LINKS: number =
  vs.citations_verified_deterministic +
  vs.citations_verified_blind_agent +
  vs.parallels_verified_blind_agent;

const firstThemeEntry = themes.themes[0];
if (!firstThemeEntry) {
  throw new Error("Expected at least 1 theme in data/themes.json");
}
export const FIRST_THEME: ThemeItem = firstThemeEntry;
