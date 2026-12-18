import fs from "node:fs";
import path from "node:path";

const ROOT_DIR = path.resolve(import.meta.dirname, "../..");

function readJson(relPath) {
  return JSON.parse(fs.readFileSync(path.join(ROOT_DIR, relPath), "utf-8"));
}

export const manifest = readJson("data/manifest.json");
export const toc = readJson("data/toc.json");
export const themes = readJson("data/themes.json");
export const topics = readJson("data/indexes/topics.json");
export const sources = readJson("data/indexes/sources.json");
export const graph = readJson("data/indexes/graph.json");
const rawAuditsEntry = readJson(manifest.entrypoints.audits);
export const auditsDoc = Array.isArray(rawAuditsEntry?.audits)
  ? rawAuditsEntry
  : {
      schema_version: rawAuditsEntry?.schema_version || "1.0.0",
      audits: (rawAuditsEntry?.files || []).flatMap((rel) => readJson(rel).audits || []),
    };
export const unresolvedDoc = readJson(manifest.entrypoints.unresolved_sources);

export const flatToc = [];
export const tocById = {};

for (const vol of toc.volumes || []) {
  for (const sec of vol.sections || []) {
    for (const yr of sec.years || []) {
      for (const m of yr.maamarim || []) {
        const enriched = {
          ...m,
          volume_title_he: vol.title_he,
          section_id: sec.section_id,
          section_title_he: sec.title_he,
          year_he: yr.year_he,
          year_numeric: yr.year_numeric,
          historical_era: yr.historical_era,
          era_label_he: yr.era_label_he,
        };
        flatToc.push(enriched);
        tocById[m.maamar_id] = enriched;
      }
    }
  }
}

export function loadMaamar(maamarId) {
  const entry = tocById[maamarId];
  if (!entry) throw new Error(`Unknown maamar_id in toc.json: ${maamarId}`);
  return readJson(entry.shard_path);
}

function findMaamarIdWithCitation(predicate, fallbackId) {
  for (const entry of flatToc) {
    const doc = readJson(entry.shard_path);
    if ((doc.citations || []).some(predicate)) {
      return entry.maamar_id;
    }
  }
  return fallbackId;
}

export const FIRST_MAAMAR_ID = flatToc[0].maamar_id; // vayeshev-5671-01
export const SECOND_MAAMAR_ID = flatToc[1].maamar_id; // vayeshev-5671-02
export const RICH_MAAMAR_ID = "vayeshev-5680-01";
export const EXT_PROVIDER_MAAMAR_ID = findMaamarIdWithCitation(
  (c) =>
    c.source_provider === "otzaria" &&
    Boolean(c.source_url) &&
    Boolean((c.source_license || "").trim() || (c.source_version_title || "").trim()),
  "vayeshev-5671-04"
);
export const VAGUE_ATTR_MAAMAR_ID = findMaamarIdWithCitation(
  (c) => Boolean((c.attribution_note_he || "").trim()),
  "vayeshev-5672-01"
);

const vs = manifest.verification_summary;
export const MANIFEST_TOTAL_MAAMARIM = vs.total_maamarim;
export const MANIFEST_TOTAL_VERIFIED_LINKS =
  (vs.citations_verified_deterministic || 0) +
  (vs.citations_verified_blind_agent || 0) +
  (vs.parallels_verified_blind_agent || 0);

export const FIRST_THEME = themes.themes[0];
