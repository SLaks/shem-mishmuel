import type { NumberedCitation } from "./makorSegments.ts";
import type { BlueprintStageKind, BlueprintStageNode } from "../components/reader/ArgumentBlueprint.tsx";
import type { ConnectedBacklinkItem } from "../components/reader/BacklinksFooter.tsx";
import type { CompassNodeItem, CompassQuadrantsData } from "../components/reader/CompassEgoGraph.tsx";
import type { DiyukAlignmentView } from "../components/reader/DiyukWordDiff.tsx";
import type { SanitizedLexiconEntry } from "../components/reader/WordLookupPopover.tsx";
import type {
  GenealogyTreeNodeView,
  SciteReverseSourceItem,
  ShortestPathBridgeRoute,
} from "../components/views/GraphExplorerPanel.tsx";
import { matchesQuery } from "../../search-matcher.js";
import { formatRefUi } from "../i18n/strings.ts";
import { diffQuoteAgainstSource } from "../lib/diyukDiff.ts";
import {
  buildCompassEgoGraph,
  buildMaamarArgumentBlueprint,
  compileGraphTopology,
  findIdfShortestPaths,
  getMaamarIncomingBacklinks,
  type CompiledGraphIndex,
  type CompassNeighborItem,
} from "../lib/graphQuery.ts";
import { buildQrSvgPath, encodeQrMatrix } from "../lib/qrSvg.ts";
import {
  buildNoteToNotePointers,
  detectDiscoursePivots,
  profileMaamarDifficulty,
  profileTocStatsTimeBucket,
} from "../lib/readingLens.ts";
import {
  defaultSefariaLookupClient,
  generateHebrewLookupCandidates,
  type SefariaLexiconSense,
} from "../lib/sefariaLookup.ts";
import {
  decodeStandoffLayerFromHash,
  encodeStandoffLayerToHash,
  type StandoffAnnotation,
} from "../lib/standoffShare.ts";
import type { AppBridgeActions } from "../state/appBridge.ts";
import type {
  GraphDocument,
  Maamar,
  SharedStandoffPack,
  TocEntry,
  WordLookupTarget,
} from "../types/corpus.ts";
import { stripNikudStr } from "../utils/format.ts";

export type GraphTopologyPayload = unknown;

const compiledTopologyCache = new WeakMap<object, CompiledGraphIndex>();

function getCompiledTopology(rawDoc: unknown): CompiledGraphIndex | null {
  if (typeof rawDoc !== "object" || rawDoc === null) return null;
  const cached = compiledTopologyCache.get(rawDoc);
  if (cached !== undefined) return cached;
  const compiled = compileGraphTopology(rawDoc);
  if (compiled.nodes.length === 0) return null;
  compiledTopologyCache.set(rawDoc, compiled);
  return compiled;
}

export function classifyMaamarTimeBucket(entry: TocEntry): "5m" | "15m" | "30m" {
  const { timeBucket } = profileTocStatsTimeBucket(entry.stats);
  return timeBucket === "30m+" ? "30m" : timeBucket;
}

export function computeSegmentHeatMap(
  maamar: Maamar,
): Readonly<Record<number, number>> {
  const profile = profileMaamarDifficulty(maamar);
  const out: Record<number, number> = {};
  for (const sh of profile.segmentHeats) {
    out[sh.segIndex] = Math.max(0.12, sh.heat);
  }
  return out;
}

export function findDiscoursePivotRanges(
  rawText: string,
): readonly { readonly start: number; readonly end: number }[] {
  return detectDiscoursePivots(rawText).map((sp) => ({
    start: sp.start,
    end: sp.end,
  }));
}

export function computeNoteToNotePointers(
  numberedCits: readonly NumberedCitation[],
): Readonly<Record<string, number>> {
  const map = buildNoteToNotePointers(numberedCits);
  const out: Record<string, number> = {};
  for (const [citId, ptr] of map.entries()) {
    out[citId] = ptr.targetFootnoteNum;
  }
  return out;
}

export function buildDiyukWordAlignment(
  quoteHe: string,
  sourceHe: string,
): DiyukAlignmentView {
  const diff = diffQuoteAgainstSource(quoteHe, sourceHe, {
    trimLongSourceContext: true,
    contextTokens: 3,
  });
  return {
    quoteTokens: diff.quoteTokens.map((t) => ({
      text: t.surface,
      kind: t.kind,
      partnerIndex: t.partnerIndex,
    })),
    sourceTokens: diff.sourceTokens.map((t) => ({
      text: t.surface,
      kind: t.kind,
      partnerIndex: t.partnerIndex,
    })),
  };
}

export function buildMaamarBlueprintNodes(
  maamar: Maamar,
): readonly BlueprintStageNode[] {
  const bp = buildMaamarArgumentBlueprint(maamar);
  return bp.nodes.slice(0, 10).map((node) => {
    const stage: BlueprintStageKind =
      node.stage === "mashal_makor" ? "mashal" : node.stage;
    const primaryKushya = node.raisedKushyaIds[0] ?? node.resolvesKushyaIds[0];
    return {
      id: node.id,
      stage,
      segIndex: node.segIndex,
      summaryHe: node.summaryHe,
      ...(primaryKushya !== undefined ? { kushyaId: primaryKushya } : {}),
    };
  });
}

function mapCompassNeighborToUi(
  nb: CompassNeighborItem,
  tocById: Readonly<Record<string, TocEntry>>,
  buildMaamarUrl?: AppBridgeActions["buildMaamarUrl"],
): CompassNodeItem {
  const cleanMid = nb.nodeId.startsWith("maamar:")
    ? nb.nodeId.slice("maamar:".length)
    : nb.nodeId;
  const te = nb.nodeKind === "Maamar" ? tocById[cleanMid] : undefined;
  const internalHref =
    te !== undefined
      ? buildMaamarUrl?.(cleanMid, { seg: nb.segIndex ?? null }) ??
        `/maamar/${cleanMid}`
      : undefined;
  const externalUrl =
    nb.sefariaRef !== undefined && nb.sefariaRef !== "" && te === undefined
      ? `https://www.sefaria.org/${encodeURIComponent(nb.sefariaRef.replace(/ /g, "_"))}`
      : undefined;
  return {
    id: nb.nodeId,
    labelHe: te?.header_he ?? nb.labelHe,
    ...(te?.year_he !== undefined
      ? { subLabelHe: te.year_he }
      : nb.year !== undefined
        ? { subLabelHe: String(nb.year) }
        : {}),
    edgeKind: nb.strokeStyle === "solid" ? "verified" : "inferred",
    ...(internalHref !== undefined ? { internalHref } : {}),
    ...(externalUrl !== undefined ? { externalUrl } : {}),
    ...(te !== undefined
      ? { targetMaamarId: cleanMid, targetSegIndex: nb.segIndex ?? null }
      : {}),
  };
}

export function buildCompassQuadrants(
  maamar: Maamar,
  tocById: Readonly<Record<string, TocEntry>>,
  graphDoc: GraphDocument | null,
  topologyDoc: unknown,
  buildMaamarUrl?: AppBridgeActions["buildMaamarUrl"],
): CompassQuadrantsData {
  const compiled =
    getCompiledTopology(topologyDoc) ??
    compileGraphTopology({ nodes: [], edges: [] });
  const ego = buildCompassEgoGraph(compiled, maamar.maamar_id, {
    maamar,
    maxPerQuadrant: 6,
  });

  const topRoots = ego.top.map((n) =>
    mapCompassNeighborToUi(n, tocById, buildMaamarUrl),
  );
  const rightPredecessors = [...ego.right.map((n) =>
    mapCompassNeighborToUi(n, tocById, buildMaamarUrl),
  )];
  const leftEvolutions = [...ego.left.map((n) =>
    mapCompassNeighborToUi(n, tocById, buildMaamarUrl),
  )];
  const bottomConcepts = [...ego.bottom.map((n) =>
    mapCompassNeighborToUi(n, tocById, buildMaamarUrl),
  )];

  // Enrich from section siblings & graph.json if topology shard wasn't loaded yet
  if (compiled.nodes.length === 0) {
    for (const entry of Object.values(tocById)) {
      if (entry.maamar_id === maamar.maamar_id || entry.section_id !== maamar.section_id) {
        continue;
      }
      const href = buildMaamarUrl?.(entry.maamar_id) ?? `/maamar/${entry.maamar_id}`;
      const item: CompassNodeItem = {
        id: `sib-${entry.maamar_id}`,
        labelHe: entry.header_he,
        subLabelHe: entry.year_he ?? "",
        edgeKind: "inferred",
        internalHref: href,
        targetMaamarId: entry.maamar_id,
        targetSegIndex: null,
      };
      if ((entry.year_numeric ?? 0) < maamar.year.numeric && rightPredecessors.length < 6) {
        rightPredecessors.push(item);
      } else if ((entry.year_numeric ?? 0) > maamar.year.numeric && leftEvolutions.length < 6) {
        leftEvolutions.push(item);
      }
    }

    for (const km of graphDoc?.kushya_matrix ?? []) {
      if (bottomConcepts.length >= 6) break;
      if (km.occurrences.some((o) => o.maamar_id === maamar.maamar_id)) {
        const other = km.occurrences.find((o) => o.maamar_id !== maamar.maamar_id);
        bottomConcepts.push({
          id: `km-${km.kushya_id}`,
          labelHe: km.label_he,
          ...(other !== undefined ? { subLabelHe: other.title_he } : {}),
          edgeKind: "inferred",
          ...(other !== undefined
            ? {
                internalHref:
                  buildMaamarUrl?.(other.maamar_id, { seg: other.seg_index }) ??
                  `/maamar/${other.maamar_id}`,
                targetMaamarId: other.maamar_id,
                targetSegIndex: other.seg_index,
              }
            : {}),
        });
      }
    }
  }

  return {
    topRoots: topRoots.slice(0, 6),
    rightPredecessors: rightPredecessors.slice(0, 6),
    leftEvolutions: leftEvolutions.slice(0, 6),
    bottomConcepts: bottomConcepts.slice(0, 6),
  };
}

export function buildBacklinksForMaamar(
  maamar: Maamar,
  tocById: Readonly<Record<string, TocEntry>>,
  graphDoc: GraphDocument | null,
  topologyDoc?: unknown,
): readonly ConnectedBacklinkItem[] {
  const out: ConnectedBacklinkItem[] = [];
  const seen = new Set<string>();
  const push = (item: ConnectedBacklinkItem): void => {
    if (item.maamarId === maamar.maamar_id || tocById[item.maamarId] === undefined) {
      return;
    }
    if (seen.has(item.maamarId)) return;
    seen.add(item.maamarId);
    out.push(item);
  };

  const compiled = getCompiledTopology(topologyDoc);
  if (compiled !== null) {
    for (const inc of getMaamarIncomingBacklinks(compiled, maamar.maamar_id)) {
      push({
        maamarId: inc.sourceMaamarId,
        segIndex: inc.segIndex ?? null,
        relationHe: inc.edgeKind === "self_ref" ? "מצטט מאמר זה" : "הקבלה נכנסת",
        relationEn: inc.edgeKind === "self_ref" ? "Incoming Self-Reference" : "Incoming Parallel",
      });
    }
  }

  for (const sr of maamar.self_refs ?? []) {
    if (sr.target_maamar_id !== undefined && sr.target_maamar_id !== "") {
      push({
        maamarId: sr.target_maamar_id,
        segIndex: sr.target_seg_index ?? null,
        relationHe: "הפניה עצמית מפורשת",
        relationEn: "Explicit Self-Reference",
        ...(sr.target_summary_he !== undefined ? { snippetHe: sr.target_summary_he } : {}),
      });
    }
  }

  for (const km of graphDoc?.kushya_matrix ?? []) {
    if (km.occurrences.some((o) => o.maamar_id === maamar.maamar_id)) {
      for (const occ of km.occurrences) {
        push({
          maamarId: occ.maamar_id,
          segIndex: occ.seg_index,
          relationHe: `קושיא חוזרת: ${km.label_he}`,
          relationEn: `Shared Kushya: ${km.label_he}`,
          ...(occ.kushya_excerpt_he !== undefined
            ? { snippetHe: occ.kushya_excerpt_he }
            : {}),
        });
      }
    }
  }

  for (const hb of graphDoc?.halacha_bridge_graph ?? []) {
    if (hb.occurrences.some((o) => o.maamar_id === maamar.maamar_id)) {
      for (const occ of hb.occurrences) {
        push({
          maamarId: occ.maamar_id,
          segIndex: occ.seg_index,
          relationHe: `גשר הלכה: ${hb.halacha_display_he ?? hb.halacha_work_he ?? ""}`,
          relationEn: `Halacha Bridge: ${hb.halacha_display_he ?? hb.halacha_work_he ?? ""}`,
        });
      }
    }
  }

  return out.slice(0, 10);
}

export function buildSciteExplorerItems(
  graphDoc: GraphDocument | null,
  q: string,
): readonly SciteReverseSourceItem[] {
  if (graphDoc === null) return [];
  const items: SciteReverseSourceItem[] = [];
  for (const entry of graphDoc.citation_expounder_graph ?? []) {
    if (
      q !== "" &&
      !matchesQuery(
        [
          entry.display_he,
          entry.base_ref,
          ...entry.angles.map((a) => a.angle_label_he),
        ],
        q,
        { domain: "topic" },
      )
    ) {
      continue;
    }
    let expoundsCount = 0;
    let bridgeCount = 0;
    const angleGroups = entry.angles.map((ang, aIdx) => {
      const isDifficulty = /קושי|דקדוק|סתיר/.test(ang.angle_label_he);
      if (isDifficulty) bridgeCount += ang.sm_occurrences.length;
      else expoundsCount += ang.sm_occurrences.length;
      return {
        angleId: ang.angle_id,
        angleLabelHe: ang.angle_label_he,
        occurrences: ang.sm_occurrences.map((occ) => ({
          maamarId: occ.maamar_id,
          segIndex: occ.seg_index,
          intentLabelHe:
            aIdx === 0 && !isDifficulty
              ? "דורש ומבאר"
              : isDifficulty
                ? "מקשה ומתרץ"
                : "זווית נוספת",
        })),
      };
    });
    const totalCitations = expoundsCount + bridgeCount;
    const tallies = [
      ...(expoundsCount > 0
        ? [
            {
              intentKey: "expounds",
              labelHe: "דורש ומבאר",
              labelEn: "Expounds",
              count: expoundsCount,
            },
          ]
        : []),
      ...(bridgeCount > 0
        ? [
            {
              intentKey: "resolves",
              labelHe: "מקשה ומתרץ",
              labelEn: "Questions & Resolves",
              count: bridgeCount,
            },
          ]
        : []),
    ];
    items.push({
      sourceRef: entry.base_ref,
      displayHe: entry.display_he,
      totalCitations,
      tallies,
      angleGroups,
    });
  }
  return items;
}

export function buildGenealogyRoots(
  graphDoc: GraphDocument | null,
  q: string,
): readonly GenealogyTreeNodeView[] {
  if (graphDoc === null) return [];
  const roots: GenealogyTreeNodeView[] = [];
  for (const trd of graphDoc.lineage_triads ?? []) {
    if (
      q !== "" &&
      !matchesQuery(
        [
          trd.title_he,
          ...(trd.root_nodes ?? []).map((r) => r.display_ref_he ?? r.target_sefer_he ?? ""),
          ...(trd.avnei_nezer_nodes ?? []).map((a) => a.display_ref_he ?? a.target_sefer_he ?? ""),
        ],
        q,
        { domain: "topic" },
      )
    ) {
      continue;
    }
    const smLeaf: GenealogyTreeNodeView = {
      id: `gen-sm-${trd.triad_id}`,
      tier: 7,
      tierLabelHe: "שם משמואל",
      displayHe: trd.title_he,
      isGhost: false,
      maamarId: trd.maamar_id,
      children: [],
    };
    const anNodes: GenealogyTreeNodeView[] =
      (trd.avnei_nezer_nodes?.length ?? 0) > 0
        ? (trd.avnei_nezer_nodes ?? []).slice(0, 2).map((an, idx) => ({
            id: `gen-an-${trd.triad_id}-${String(idx)}`,
            tier: 6,
            tierLabelHe: "אבני נזר / קוצק",
            displayHe: formatRefUi(an.sefaria_ref, an.display_ref_he ?? an.target_sefer_he),
            isGhost: an.source_text_available === false,
            children: idx === 0 ? [smLeaf] : [],
          }))
        : [
            {
              id: `gen-an-ghost-${trd.triad_id}`,
              tier: 6,
              tierLabelHe: "חוליית ביניים משוחזרת",
              displayHe: "מסורת סוכטשוב",
              isGhost: true,
              children: [smLeaf],
            },
          ];
    const firstRoot = trd.root_nodes?.[0];
    roots.push({
      id: `gen-root-${trd.triad_id}`,
      tier: 3,
      tierLabelHe: "שורש בראשונים / מהר״ל",
      displayHe:
        firstRoot !== undefined
          ? formatRefUi(
              firstRoot.sefaria_ref,
              firstRoot.display_ref_he ?? firstRoot.target_sefer_he,
            )
          : (trd.shared_anchors?.[0] ?? trd.title_he),
      isGhost: firstRoot?.source_text_available === false,
      children: anNodes,
    });
  }
  return roots;
}

export function findShortestBridges(
  fromMaamarId: string,
  toMaamarId: string,
  graphDoc: GraphDocument | null,
  tocById: Readonly<Record<string, TocEntry>>,
  topologyDoc?: unknown,
): readonly ShortestPathBridgeRoute[] {
  if (fromMaamarId === "" || toMaamarId === "" || fromMaamarId === toMaamarId) {
    return [];
  }

  const compiled = getCompiledTopology(topologyDoc);
  if (compiled !== null) {
    const paths = findIdfShortestPaths(compiled, fromMaamarId, toMaamarId, {
      k: 3,
      minHops: 2,
      maxHops: 4,
      diversifyIntermediates: true,
    });
    if (paths.length > 0) {
      return paths.map((p, idx) => ({
        pathId: `idf-path-${String(idx + 1)}-${p.nodes.map((n) => n.id).join("|")}`,
        totalCost: p.totalCost,
        hops: p.nodes.map((node, hIdx) => {
          const cleanMid = node.id.startsWith("maamar:")
            ? node.id.slice("maamar:".length)
            : node.kind === "Maamar"
              ? node.id
              : undefined;
          const step = p.steps[hIdx];
          return {
            nodeId: node.id,
            labelHe:
              (cleanMid !== undefined ? tocById[cleanMid]?.header_he : undefined) ??
              node.labelHe,
            kindLabelHe: node.kind,
            ...(step !== undefined ? { edgeToNextHe: step.edgeKind } : {}),
            ...(cleanMid !== undefined ? { maamarId: cleanMid, segIndex: null } : {}),
          };
        }),
      }));
    }
  }

  if (graphDoc === null) return [];

  // Fallback over graph.json hubs when graph_topology.json is not yet present
  interface AdjEdge {
    readonly to: string;
    readonly cost: number;
    readonly edgeLabelHe: string;
  }
  const adj = new Map<string, AdjEdge[]>();
  const nodeMeta = new Map<
    string,
    {
      readonly labelHe: string;
      readonly kindLabelHe: string;
      readonly maamarId?: string;
      readonly segIndex?: number | null;
    }
  >();

  const ensureNode = (
    id: string,
    meta: {
      readonly labelHe: string;
      readonly kindLabelHe: string;
      readonly maamarId?: string;
      readonly segIndex?: number | null;
    },
  ): void => {
    if (!nodeMeta.has(id)) nodeMeta.set(id, meta);
    if (!adj.has(id)) adj.set(id, []);
  };
  const addUndirected = (a: string, b: string, cost: number, edgeLabelHe: string): void => {
    adj.get(a)?.push({ to: b, cost, edgeLabelHe });
    adj.get(b)?.push({ to: a, cost, edgeLabelHe });
  };

  for (const te of Object.values(tocById)) {
    ensureNode(`m:${te.maamar_id}`, {
      labelHe: te.header_he,
      kindLabelHe: `מאמר (${te.year_he ?? ""})`,
      maamarId: te.maamar_id,
      segIndex: null,
    });
  }

  const totalMaamarim = Math.max(10, Object.keys(tocById).length);
  const idfCost = (df: number): number => {
    const idf = Math.log(1 + totalMaamarim / Math.max(1, df));
    return Number((1 / Math.max(0.25, idf)).toFixed(3));
  };

  for (const km of graphDoc.kushya_matrix ?? []) {
    const hid = `km:${km.kushya_id}`;
    ensureNode(hid, { labelHe: km.label_he, kindLabelHe: "קושיא משותפת" });
    const c = idfCost(km.occurrences.length);
    for (const occ of km.occurrences) {
      const mid = `m:${occ.maamar_id}`;
      if (adj.has(mid)) addUndirected(mid, hid, c, "חולק קושיא");
    }
  }
  for (const hb of graphDoc.halacha_bridge_graph ?? []) {
    const hid = `hb:${hb.bridge_id}`;
    ensureNode(hid, {
      labelHe: hb.halacha_display_he ?? hb.halacha_work_he ?? hb.halacha_ref ?? hb.bridge_id,
      kindLabelHe: "גשר הלכה",
    });
    const c = idfCost(hb.occurrences.length);
    for (const occ of hb.occurrences) {
      const mid = `m:${occ.maamar_id}`;
      if (adj.has(mid)) addUndirected(mid, hid, c, "גשר הלכה–חסידות");
    }
  }
  for (const ms of graphDoc.mashal_index ?? []) {
    const hid = `ms:${ms.mashal_id}`;
    ensureNode(hid, { labelHe: ms.title_he, kindLabelHe: "משל משותף" });
    const c = idfCost(ms.occurrences.length);
    for (const occ of ms.occurrences) {
      const mid = `m:${occ.maamar_id}`;
      if (adj.has(mid)) addUndirected(mid, hid, c, "משל משותף");
    }
  }
  for (const ex of graphDoc.citation_expounder_graph ?? []) {
    const hid = `ex:${ex.base_ref}`;
    const occs = ex.angles.flatMap((a) => a.sm_occurrences);
    ensureNode(hid, { labelHe: ex.display_he, kindLabelHe: "מקור משותף" });
    const c = idfCost(occs.length);
    for (const occ of occs) {
      const mid = `m:${occ.maamar_id}`;
      if (adj.has(mid)) addUndirected(mid, hid, c, "דורש מקור משותף");
    }
  }

  const startId = `m:${fromMaamarId}`;
  const goalId = `m:${toMaamarId}`;
  if (!adj.has(startId) || !adj.has(goalId)) return [];

  interface PathState {
    readonly nodes: readonly string[];
    readonly edgeLabels: readonly string[];
    readonly cost: number;
  }
  const queue: PathState[] = [{ nodes: [startId], edgeLabels: [], cost: 0 }];
  const found: ShortestPathBridgeRoute[] = [];
  const usedHubSignatures = new Set<string>();
  let expansions = 0;

  while (queue.length > 0 && found.length < 3 && expansions < 2400) {
    queue.sort((a, b) => a.cost - b.cost);
    const cur = queue.shift();
    if (cur === undefined) break;
    expansions += 1;
    const last = cur.nodes[cur.nodes.length - 1];
    if (last === undefined) continue;

    if (last === goalId) {
      const hubSig = cur.nodes.slice(1, -1).join("|");
      if (usedHubSignatures.has(hubSig)) continue;
      usedHubSignatures.add(hubSig);
      found.push({
        pathId: `bridge-${String(found.length + 1)}-${hubSig}`,
        totalCost: cur.cost,
        hops: cur.nodes.map((nid, idx) => {
          const meta = nodeMeta.get(nid) ?? { labelHe: nid, kindLabelHe: "" };
          const edgeNext = cur.edgeLabels[idx];
          return {
            nodeId: nid,
            labelHe: meta.labelHe,
            kindLabelHe: meta.kindLabelHe,
            ...(edgeNext !== undefined ? { edgeToNextHe: edgeNext } : {}),
            ...(meta.maamarId !== undefined ? { maamarId: meta.maamarId } : {}),
            ...(meta.segIndex !== undefined ? { segIndex: meta.segIndex } : {}),
          };
        }),
      });
      continue;
    }

    if (cur.nodes.length >= 7) continue;
    for (const edge of adj.get(last) ?? []) {
      if (cur.nodes.includes(edge.to)) continue;
      queue.push({
        nodes: [...cur.nodes, edge.to],
        edgeLabels: [...cur.edgeLabels, edge.edgeLabelHe],
        cost: Number((cur.cost + edge.cost).toFixed(3)),
      });
    }
  }

  return found;
}

export function generateWordLookupCandidates(rawWord: string): readonly string[] {
  return generateHebrewLookupCandidates(rawWord).map((c) => c.form);
}

function flattenLexiconSenseDefs(
  senses: readonly SefariaLexiconSense[],
  out: string[],
): void {
  for (const s of senses) {
    if (out.length >= 5) return;
    if (s.definitionText !== "") out.push(s.definitionText);
    if (s.children.length > 0) flattenLexiconSenseDefs(s.children, out);
  }
}

export async function queryLiveSefariaWords(
  word: string,
  lookupRef: string | undefined,
  signal?: AbortSignal,
): Promise<{
  readonly status: "ok" | "offline" | "empty";
  readonly entries: readonly SanitizedLexiconEntry[];
}> {
  const res = await defaultSefariaLookupClient.lookupWord(word, {
    lookupRef,
    signal,
  });
  if (res.status === "offline") {
    return { status: "offline", entries: [] };
  }
  if (res.status !== "ok" || res.entries.length === 0) {
    return { status: "empty", entries: [] };
  }
  return {
    status: "ok",
    entries: res.entries.map((entry) => {
      const defs: string[] = [];
      flattenLexiconSenseDefs(entry.senses, defs);
      return {
        headword: entry.headword,
        lexiconName: entry.lexiconName,
        ...(entry.languageCode !== undefined ? { languageCode: entry.languageCode } : {}),
        definitions: defs.slice(0, 5),
        sefariaUrl: entry.attributionUrl,
      };
    }),
  };
}

const HEBREW_WORD_CHAR_RE = /[\u0591-\u05C7\u05D0-\u05EA"'״׳]/;

export function extractClickedHebrewWord(e: {
  readonly clientX: number;
  readonly clientY: number;
  readonly target: EventTarget | null;
}): WordLookupTarget | null {
  const targetEl = e.target instanceof Element ? e.target : null;
  if (targetEl === null) return null;
  const passage = targetEl.closest(".makor-passage");
  const segBlock = targetEl.closest<HTMLElement>(".segment-block[data-seg]");
  if (passage === null || segBlock === null) return null;

  const segIndex = Number(segBlock.dataset["seg"] ?? 0);
  if (!Number.isFinite(segIndex) || segIndex <= 0) return null;

  let textNode: Node | null = null;
  let offset = 0;

  const docCaret = document as unknown as {
    readonly caretPositionFromPoint?: (
      x: number,
      y: number,
    ) => { readonly offsetNode: Node; readonly offset: number } | null;
    readonly caretRangeFromPoint?: (x: number, y: number) => Range | null;
  };

  if (typeof docCaret.caretPositionFromPoint === "function") {
    const pos = docCaret.caretPositionFromPoint(e.clientX, e.clientY);
    if (pos !== null) {
      textNode = pos.offsetNode;
      offset = pos.offset;
    }
  } else if (typeof docCaret.caretRangeFromPoint === "function") {
    const rng = docCaret.caretRangeFromPoint(e.clientX, e.clientY);
    if (rng !== null) {
      textNode = rng.startContainer;
      offset = rng.startOffset;
    }
  }

  if (textNode?.nodeType !== Node.TEXT_NODE) {
    const firstText = Array.from(targetEl.childNodes).find(
      (n) => n.nodeType === Node.TEXT_NODE && (n.textContent?.trim() ?? "") !== "",
    );
    if (firstText === undefined) return null;
    textNode = firstText;
    offset = 0;
  }

  const content = textNode.textContent ?? "";
  if (content === "") return null;

  let idx = Math.min(Math.max(0, offset), content.length - 1);
  if (
    !HEBREW_WORD_CHAR_RE.test(content[idx] ?? "") &&
    idx > 0 &&
    HEBREW_WORD_CHAR_RE.test(content[idx - 1] ?? "")
  ) {
    idx -= 1;
  }
  if (!HEBREW_WORD_CHAR_RE.test(content[idx] ?? "")) return null;

  let start = idx;
  while (start > 0 && HEBREW_WORD_CHAR_RE.test(content[start - 1] ?? "")) {
    start -= 1;
  }
  let end = idx + 1;
  while (end < content.length && HEBREW_WORD_CHAR_RE.test(content[end] ?? "")) {
    end += 1;
  }

  const pointedWord = content
    .slice(start, end)
    .replace(/^[.,;:()"']+|[.,;:()"']+$/g, "");
  const rawWord = stripNikudStr(pointedWord);
  if (rawWord.replace(/[^\u05D0-\u05EA]/g, "").length < 2) return null;

  return {
    rawWord,
    pointedWord,
    segIndex,
    left: e.clientX,
    top: e.clientY,
  };
}

export async function encodeChavrusaLayerHash(
  pack: SharedStandoffPack,
): Promise<string> {
  const annotations: StandoffAnnotation[] = pack.items.map((item, idx) => ({
    id: `ann-${String(idx + 1)}`,
    segIndex: item.segIndex,
    tier: item.exact !== "" ? "key_phrase" : "note",
    selector: {
      type: "TextQuoteSelector",
      exact: item.exact !== "" ? item.exact : "·",
      ...(item.prefix !== undefined ? { prefix: item.prefix } : {}),
      ...(item.suffix !== undefined ? { suffix: item.suffix } : {}),
    },
    ...(item.note !== undefined && item.note !== "" ? { note: item.note } : {}),
  }));

  return encodeStandoffLayerToHash({
    v: 1,
    maamarId: pack.maamarId,
    ...(pack.titleHe !== undefined ? { title: pack.titleHe } : {}),
    annotations,
  });
}

export async function decodeChavrusaLayerHash(
  hash: string,
): Promise<SharedStandoffPack | null> {
  const res = await decodeStandoffLayerFromHash(hash);
  if (!res.ok) return null;
  return {
    maamarId: res.pack.maamarId,
    ...(res.pack.title !== undefined ? { titleHe: res.pack.title } : {}),
    items: res.pack.annotations.map((ann) => ({
      segIndex: ann.segIndex,
      exact: ann.selector.exact === "·" ? "" : ann.selector.exact,
      ...(ann.selector.prefix !== undefined ? { prefix: ann.selector.prefix } : {}),
      ...(ann.selector.suffix !== undefined ? { suffix: ann.selector.suffix } : {}),
      ...(ann.note !== undefined ? { note: ann.note } : {}),
    })),
  };
}

export function buildQrSvgPathData(url: string): {
  readonly size: number;
  readonly pathD: string;
} {
  const matrix = encodeQrMatrix(url);
  const pathData = buildQrSvgPath(matrix, 2);
  return {
    size: pathData.viewBoxSize,
    pathD: pathData.pathD,
  };
}
