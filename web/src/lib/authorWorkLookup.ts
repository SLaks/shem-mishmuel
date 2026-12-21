/**
 * Pure, zero-DOM resolver for Author, Work, and Chassidic Court profile popups
 * across `/topics/lineage`, Citation Genealogy Tree, and Shortest-Path Bridge.
 *
 * Uses `CompiledGraphIndex` (`data/indexes/graph_topology.json`) when available
 * plus `GraphDocument.lineage_triads` as a secondary source so EVERY author and
 * work label displays real corpus metadata, connected works/sources/discourses,
 * and cross-links (including compound multi-master attributions).
 */

import type { GraphDocument, LineageTriadItem } from "../types/corpus.ts";
import { toSefariaUrl } from "../utils/format.ts";
import type {
  ChronologyTier,
  CompiledGraphIndex,
  GraphNode,
  GraphNodeKind,
} from "./graphQuery.ts";
import {
  normalizeHebrewLookupKey,
  resolveAllMasterIdsForText,
} from "./masterLookup.ts";

export type AuthorWorkEntityKind = "Author" | "Work" | "ChassidicCourt";

export interface AuthorWorkPopupTarget {
  readonly id: string;
  readonly kind: AuthorWorkEntityKind;
  readonly labelHe: string;
  readonly nodeId?: string | undefined;
  readonly workLabelHe?: string | undefined;
  readonly sefariaRef?: string | undefined;
  readonly noteHe?: string | undefined;
  readonly stream?: string | undefined;
  readonly court?: string | undefined;
  readonly year?: number | undefined;
  readonly tier?: ChronologyTier | undefined;
}

export interface AuthorWorkRelatedLink {
  readonly nodeId: string;
  readonly kind: AuthorWorkEntityKind;
  readonly labelHe: string;
}

export interface AuthorWorkSourceItem {
  readonly nodeId: string;
  readonly labelHe: string;
  readonly sefariaRef?: string | undefined;
  readonly externalUrl?: string | undefined;
}

export interface AuthorWorkDiscourseItem {
  readonly maamarId: string;
  readonly labelHe: string;
  readonly segIndex?: number | undefined;
  readonly noteHe?: string | undefined;
}

export interface ResolvedAuthorWorkProfile {
  readonly nodeId?: string | undefined;
  readonly kind: AuthorWorkEntityKind;
  readonly titleHe: string;
  readonly tier?: ChronologyTier | undefined;
  readonly year?: number | undefined;
  readonly court?: string | undefined;
  readonly stream?: string | undefined;
  readonly df: number;
  readonly dynastyMasterIds: readonly string[];
  readonly linkedAuthors: readonly AuthorWorkRelatedLink[];
  readonly linkedWorks: readonly AuthorWorkRelatedLink[];
  readonly linkedSources: readonly AuthorWorkSourceItem[];
  readonly linkedDiscourses: readonly AuthorWorkDiscourseItem[];
  readonly notesHe: readonly string[];
  readonly sefariaSearchQuery: string;
  readonly sourcesIndexQuery: string;
}

/**
 * Curated high-precision alias map for observed spelling variants in
 * `lineage_triads` that differ slightly from `graph_topology.json` `label_he`.
 * Deliberately excludes ambiguous or mis-mapped entries (e.g. `רבי יחזקאל פנט`).
 */
const OBSERVED_NODE_ID_ALIASES: Readonly<Record<string, string>> = {
  "רבי חיים מצרנוביץ": "author:beer_mayim_chaim",
  "רבי אברהם דב מאבריטש": "author:bat_ayin",
  "ספר עבודת ישראל מהמגיד מקאזניץ": "author:maggid_kozhnitz",
  "המגיד מקאזניץ": "author:maggid_kozhnitz",
  "פסיקתא רבתי": "work:pesikta_rabbati",
  "עבודת ישראל": "work:avodat_yisrael",
};

const NODE_MAP_CACHE = new WeakMap<
  CompiledGraphIndex,
  {
    readonly byNormAuthor: ReadonlyMap<string, GraphNode>;
    readonly byNormWork: ReadonlyMap<string, GraphNode>;
    readonly byNormCourt: ReadonlyMap<string, GraphNode>;
  }
>();

function getNormalizedMaps(index: CompiledGraphIndex): {
  readonly byNormAuthor: ReadonlyMap<string, GraphNode>;
  readonly byNormWork: ReadonlyMap<string, GraphNode>;
  readonly byNormCourt: ReadonlyMap<string, GraphNode>;
} {
  const cached = NODE_MAP_CACHE.get(index);
  if (cached !== undefined) return cached;

  const byNormAuthor = new Map<string, GraphNode>();
  const byNormWork = new Map<string, GraphNode>();
  const byNormCourt = new Map<string, GraphNode>();

  for (const node of index.nodes) {
    const key = normalizeHebrewLookupKey(node.labelHe);
    if (key === "") continue;
    if (node.kind === "Author") {
      if (!byNormAuthor.has(key)) byNormAuthor.set(key, node);
    } else if (node.kind === "Work") {
      if (!byNormWork.has(key)) byNormWork.set(key, node);
    } else if (node.kind === "ChassidicCourt") {
      if (!byNormCourt.has(key)) byNormCourt.set(key, node);
    }
  }

  const built = { byNormAuthor, byNormWork, byNormCourt };
  NODE_MAP_CACHE.set(index, built);
  return built;
}

/**
 * Resolve a raw label or explicit `nodeId` to an `Author`, `Work`, or
 * `ChassidicCourt` node in `CompiledGraphIndex`, or `null` if unmatched.
 */
export function resolveAuthorWorkNode(
  index: CompiledGraphIndex | null,
  target: Pick<AuthorWorkPopupTarget, "nodeId" | "kind" | "labelHe">,
): GraphNode | null {
  if (index === null) return null;

  if (target.nodeId !== undefined && target.nodeId !== "") {
    const direct = index.nodeById.get(target.nodeId);
    if (
      direct !== undefined &&
      (direct.kind === "Author" || direct.kind === "Work" || direct.kind === "ChassidicCourt")
    ) {
      return direct;
    }
  }

  const norm = normalizeHebrewLookupKey(target.labelHe);
  if (norm === "") return null;

  const aliasId = OBSERVED_NODE_ID_ALIASES[norm];
  if (aliasId !== undefined) {
    const hit = index.nodeById.get(aliasId);
    if (hit !== undefined) return hit;
  }

  const { byNormAuthor, byNormWork, byNormCourt } = getNormalizedMaps(index);
  if (target.kind === "Author") {
    return byNormAuthor.get(norm) ?? byNormWork.get(norm) ?? null;
  }
  if (target.kind === "Work") {
    return byNormWork.get(norm) ?? byNormAuthor.get(norm) ?? null;
  }
  return byNormCourt.get(norm) ?? null;
}

function asEntityKind(kind: GraphNodeKind): AuthorWorkEntityKind | null {
  if (kind === "Author" || kind === "Work" || kind === "ChassidicCourt") return kind;
  return null;
}

function matchesTriadNode(
  normTarget: string,
  candidateAuthor: string | undefined,
  candidateWork: string | undefined,
  kind: AuthorWorkEntityKind,
): boolean {
  if (normTarget === "") return false;
  if (kind === "Author" && candidateAuthor !== undefined) {
    const na = normalizeHebrewLookupKey(candidateAuthor);
    if (na === normTarget) return true;
  }
  if (kind === "Work" && candidateWork !== undefined) {
    const nw = normalizeHebrewLookupKey(candidateWork);
    if (nw === normTarget) return true;
  }
  return false;
}

function pushUniqueLink(
  out: AuthorWorkRelatedLink[],
  seen: Set<string>,
  node: GraphNode,
): void {
  const k = asEntityKind(node.kind);
  if (k === null || seen.has(node.id)) return;
  seen.add(node.id);
  out.push({ nodeId: node.id, kind: k, labelHe: node.labelHe });
}

function pushUniqueSource(
  out: AuthorWorkSourceItem[],
  seen: Set<string>,
  node: GraphNode,
): void {
  if (node.kind !== "CanonicalSource" || seen.has(node.id)) return;
  seen.add(node.id);
  const ext =
    node.sefariaRef !== undefined && !node.sefariaRef.startsWith("External:")
      ? toSefariaUrl(node.sefariaRef)
      : "";
  out.push({
    nodeId: node.id,
    labelHe: node.labelHe,
    ...(node.sefariaRef !== undefined ? { sefariaRef: node.sefariaRef } : {}),
    ...(ext !== "" ? { externalUrl: ext } : {}),
  });
}

function collectGraphNeighbors(
  index: CompiledGraphIndex,
  rootNode: GraphNode,
): {
  readonly linkedAuthors: AuthorWorkRelatedLink[];
  readonly linkedWorks: AuthorWorkRelatedLink[];
  readonly linkedSources: AuthorWorkSourceItem[];
  readonly maamarNodes: GraphNode[];
  readonly court?: string | undefined;
} {
  const linkedAuthors: AuthorWorkRelatedLink[] = [];
  const linkedWorks: AuthorWorkRelatedLink[] = [];
  const linkedSources: AuthorWorkSourceItem[] = [];
  const maamarMap = new Map<string, GraphNode>();

  const seenAuthors = new Set<string>();
  const seenWorks = new Set<string>();
  const seenSources = new Set<string>();
  let court = rootNode.court;

  const visitEdges = (nodeIdx: number): { readonly works: GraphNode[]; readonly sources: GraphNode[] } => {
    const works: GraphNode[] = [];
    const sources: GraphNode[] = [];
    for (const e of index.outgoingByIdx[nodeIdx] ?? []) {
      const nb = index.nodes[e.targetIdx];
      if (nb === undefined) continue;
      if (nb.kind === "Work") {
        pushUniqueLink(linkedWorks, seenWorks, nb);
        works.push(nb);
      } else if (nb.kind === "Author") {
        pushUniqueLink(linkedAuthors, seenAuthors, nb);
      } else if (nb.kind === "CanonicalSource") {
        pushUniqueSource(linkedSources, seenSources, nb);
        sources.push(nb);
      } else if (nb.kind === "Maamar") {
        maamarMap.set(nb.id, nb);
      } else if (nb.kind === "ChassidicCourt" && court === undefined) {
        court = nb.id.startsWith("court:") ? nb.id.slice("court:".length) : nb.id;
      }
    }
    for (const e of index.incomingByIdx[nodeIdx] ?? []) {
      const nb = index.nodes[e.sourceIdx];
      if (nb === undefined) continue;
      if (nb.kind === "Author") {
        pushUniqueLink(linkedAuthors, seenAuthors, nb);
      } else if (nb.kind === "Work") {
        pushUniqueLink(linkedWorks, seenWorks, nb);
        works.push(nb);
      } else if (nb.kind === "CanonicalSource") {
        pushUniqueSource(linkedSources, seenSources, nb);
        sources.push(nb);
      } else if (nb.kind === "Maamar") {
        maamarMap.set(nb.id, nb);
      } else if (nb.kind === "ChassidicCourt" && court === undefined) {
        court = nb.id.startsWith("court:") ? nb.id.slice("court:".length) : nb.id;
      }
    }
    return { works, sources };
  };

  const hop1 = visitEdges(rootNode.idx);

  // Follow Work -> CanonicalSource -> Maamar (2 hops max, capped for anti-hairball popups)
  for (const w of hop1.works.slice(0, 6)) {
    const hop2 = visitEdges(w.idx);
    for (const src of hop2.sources.slice(0, 8)) {
      if (maamarMap.size >= 12) break;
      for (const e of index.incomingByIdx[src.idx] ?? []) {
        const nb = index.nodes[e.sourceIdx];
        if (nb?.kind === "Maamar") maamarMap.set(nb.id, nb);
        if (maamarMap.size >= 12) break;
      }
      for (const e of index.outgoingByIdx[src.idx] ?? []) {
        const nb = index.nodes[e.targetIdx];
        if (nb?.kind === "Maamar") maamarMap.set(nb.id, nb);
        if (maamarMap.size >= 12) break;
      }
    }
  }

  for (const src of hop1.sources.slice(0, 12)) {
    if (maamarMap.size >= 12) break;
    for (const e of index.incomingByIdx[src.idx] ?? []) {
      const nb = index.nodes[e.sourceIdx];
      if (nb?.kind === "Maamar") maamarMap.set(nb.id, nb);
      if (maamarMap.size >= 12) break;
    }
    for (const e of index.outgoingByIdx[src.idx] ?? []) {
      const nb = index.nodes[e.targetIdx];
      if (nb?.kind === "Maamar") maamarMap.set(nb.id, nb);
      if (maamarMap.size >= 12) break;
    }
  }

  return {
    linkedAuthors,
    linkedWorks: linkedWorks.slice(0, 12),
    linkedSources: linkedSources.slice(0, 10),
    maamarNodes: [...maamarMap.values()].slice(0, 10),
    court,
  };
}

function collectTriadFallback(
  graphDoc: GraphDocument | null,
  target: AuthorWorkPopupTarget,
): {
  readonly works: readonly AuthorWorkRelatedLink[];
  readonly sources: readonly AuthorWorkSourceItem[];
  readonly discourses: readonly AuthorWorkDiscourseItem[];
  readonly notes: readonly string[];
} {
  const works: AuthorWorkRelatedLink[] = [];
  const sources: AuthorWorkSourceItem[] = [];
  const discourses: AuthorWorkDiscourseItem[] = [];
  const notes: string[] = [];

  const seenWorks = new Set<string>();
  const seenSources = new Set<string>();
  const seenDiscourses = new Set<string>();
  const seenNotes = new Set<string>();

  const normLabel = normalizeHebrewLookupKey(target.labelHe);
  const normWork =
    target.workLabelHe !== undefined ? normalizeHebrewLookupKey(target.workLabelHe) : "";

  const pushNote = (raw: string | undefined): void => {
    const clean = (raw ?? "").trim();
    if (clean === "" || seenNotes.has(clean)) return;
    seenNotes.add(clean);
    notes.push(clean);
  };

  pushNote(target.noteHe);

  const visitTriad = (trd: LineageTriadItem): void => {
    const allNodes = [
      ...(trd.root_nodes ?? []),
      ...(trd.avnei_nezer_nodes ?? []),
    ];
    for (const n of allNodes) {
      const hitByAuthor = matchesTriadNode(normLabel, n.author_he, n.target_sefer_he, target.kind);
      const hitByWork =
        normWork !== "" &&
        n.target_sefer_he !== undefined &&
        normalizeHebrewLookupKey(n.target_sefer_he) === normWork &&
        target.kind === "Work";
      if (!hitByAuthor && !hitByWork) continue;

      if (n.target_sefer_he !== undefined && n.target_sefer_he.trim() !== "") {
        const wkKey = normalizeHebrewLookupKey(n.target_sefer_he);
        if (!seenWorks.has(wkKey) && wkKey !== normLabel) {
          seenWorks.add(wkKey);
          works.push({
            nodeId: `work-label:${n.target_sefer_he}`,
            kind: "Work",
            labelHe: n.target_sefer_he,
          });
        }
      }
      if (n.sefaria_ref !== undefined && n.sefaria_ref.trim() !== "") {
        if (!seenSources.has(n.sefaria_ref)) {
          seenSources.add(n.sefaria_ref);
          const ext = toSefariaUrl(n.sefaria_ref);
          sources.push({
            nodeId: `source:${n.sefaria_ref}`,
            labelHe: n.display_ref_he ?? n.target_sefer_he ?? n.sefaria_ref,
            sefariaRef: n.sefaria_ref,
            ...(ext !== "" ? { externalUrl: ext } : {}),
          });
        }
      }
      if (!seenDiscourses.has(trd.maamar_id)) {
        seenDiscourses.add(trd.maamar_id);
        discourses.push({
          maamarId: trd.maamar_id,
          labelHe: trd.title_he,
          ...(trd.synthesis_summary_he !== undefined
            ? { noteHe: trd.synthesis_summary_he }
            : {}),
        });
      }
      pushNote(n.one_line_note_he);
    }
  };

  for (const trd of graphDoc?.lineage_triads ?? []) {
    visitTriad(trd);
  }

  return {
    works: works.slice(0, 8),
    sources: sources.slice(0, 8),
    discourses: discourses.slice(0, 8),
    notes: notes.slice(0, 3),
  };
}

/**
 * Build a complete display profile for any Author, Work, or Chassidic Court
 * popup using `CompiledGraphIndex` + `GraphDocument.lineage_triads`.
 */
export function buildAuthorWorkProfile(
  index: CompiledGraphIndex | null,
  graphDoc: GraphDocument | null,
  target: AuthorWorkPopupTarget,
): ResolvedAuthorWorkProfile {
  const matchedNode = resolveAuthorWorkNode(index, target);
  const triadData = collectTriadFallback(graphDoc, target);

  const neighborData =
    index !== null && matchedNode !== null
      ? collectGraphNeighbors(index, matchedNode)
      : {
          linkedAuthors: [] as AuthorWorkRelatedLink[],
          linkedWorks: [] as AuthorWorkRelatedLink[],
          linkedSources: [] as AuthorWorkSourceItem[],
          maamarNodes: [] as GraphNode[],
          court: undefined,
        };

  const mergedWorks: AuthorWorkRelatedLink[] = [...neighborData.linkedWorks];
  const seenWorkKeys = new Set(mergedWorks.map((w) => normalizeHebrewLookupKey(w.labelHe)));
  for (const w of triadData.works) {
    const k = normalizeHebrewLookupKey(w.labelHe);
    if (!seenWorkKeys.has(k)) {
      seenWorkKeys.add(k);
      mergedWorks.push(w);
    }
  }
  if (
    target.workLabelHe !== undefined &&
    target.workLabelHe.trim() !== "" &&
    target.kind === "Author"
  ) {
    const wk = normalizeHebrewLookupKey(target.workLabelHe);
    if (!seenWorkKeys.has(wk)) {
      seenWorkKeys.add(wk);
      mergedWorks.unshift({
        nodeId: `work-label:${target.workLabelHe}`,
        kind: "Work",
        labelHe: target.workLabelHe,
      });
    }
  }

  const mergedSources: AuthorWorkSourceItem[] = [...neighborData.linkedSources];
  const seenSrcRefs = new Set(
    mergedSources.map((s) => s.sefariaRef ?? s.labelHe),
  );
  for (const s of triadData.sources) {
    const key = s.sefariaRef ?? s.labelHe;
    if (!seenSrcRefs.has(key)) {
      seenSrcRefs.add(key);
      mergedSources.push(s);
    }
  }
  if (
    target.sefariaRef !== undefined &&
    target.sefariaRef.trim() !== "" &&
    !seenSrcRefs.has(target.sefariaRef)
  ) {
    const ext = toSefariaUrl(target.sefariaRef);
    mergedSources.unshift({
      nodeId: `source:${target.sefariaRef}`,
      labelHe: target.workLabelHe ?? target.labelHe,
      sefariaRef: target.sefariaRef,
      ...(ext !== "" ? { externalUrl: ext } : {}),
    });
  }

  const mergedDiscourses: AuthorWorkDiscourseItem[] = [...triadData.discourses];
  const seenMids = new Set(mergedDiscourses.map((d) => d.maamarId));
  for (const mn of neighborData.maamarNodes) {
    const mid = mn.id.startsWith("maamar:") ? mn.id.slice("maamar:".length) : mn.id;
    if (!seenMids.has(mid)) {
      seenMids.add(mid);
      mergedDiscourses.push({ maamarId: mid, labelHe: mn.labelHe });
    }
  }

  const masterCandidates = resolveAllMasterIdsForText(target.labelHe);
  const effectiveKind =
    matchedNode !== null ? (asEntityKind(matchedNode.kind) ?? target.kind) : target.kind;
  const titleHe = matchedNode?.labelHe ?? target.labelHe;
  const court = matchedNode?.court ?? neighborData.court ?? target.court;
  const stream = matchedNode?.stream ?? target.stream;
  const year = matchedNode?.year ?? target.year;
  const tier = matchedNode?.tier ?? target.tier;

  return {
    ...(matchedNode !== null ? { nodeId: matchedNode.id } : {}),
    kind: effectiveKind,
    titleHe,
    ...(tier !== undefined ? { tier } : {}),
    ...(year !== undefined ? { year } : {}),
    ...(court !== undefined && court !== "" ? { court } : {}),
    ...(stream !== undefined && stream !== "" ? { stream } : {}),
    df: Math.max(matchedNode?.df ?? 0, mergedDiscourses.length),
    dynastyMasterIds: masterCandidates,
    linkedAuthors: neighborData.linkedAuthors,
    linkedWorks: mergedWorks.slice(0, 12),
    linkedSources: mergedSources.slice(0, 10),
    linkedDiscourses: mergedDiscourses.slice(0, 10),
    notesHe: triadData.notes,
    sefariaSearchQuery: target.workLabelHe ?? titleHe,
    sourcesIndexQuery: target.workLabelHe ?? titleHe,
  };
}
