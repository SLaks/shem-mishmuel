/**
 * Pure, zero-DOM graph node detail & compass popup relationship builder.
 *
 * Resolves full topic/kushya/mashal/halacha/motif/angle pages and
 * popup graph context over `CompiledGraphIndex` + `TopicsDocument` +
 * `GraphDocument` + `CollectiveMotifsDocument` + optional loaded `Maamar`.
 */

import type {
  CollectiveMotifsDocument,
  GraphDocument,
  Maamar,
  TocEntry,
  TopicsDocument,
  TopicSubtab,
} from "../types/corpus.ts";
import { formatHebrewYearDisplay, formatNumericHebrewYear, toSefariaUrl } from "../utils/format.ts";
import type {
  CompiledGraphIndex,
  GraphEdgeKind,
  GraphNode,
  GraphNodeKind,
} from "./graphQuery.ts";

export interface GraphNodeDiscourseLink {
  readonly maamarId: string;
  readonly headerHe: string;
  readonly yearHe?: string;
  readonly sectionId?: string;
  readonly segIndex?: number;
  readonly edgeKind: GraphEdgeKind | "occurrence";
  readonly excerptHe?: string;
  readonly noteHe?: string;
}

export interface GraphNodeRelatedNodeLink {
  readonly nodeId: string;
  readonly kind: GraphNodeKind;
  readonly labelHe: string;
  readonly sharedCount: number;
  readonly viaLabelHe?: string;
  readonly score: number;
}

export interface GraphNodeSourceLink {
  readonly nodeId: string;
  readonly labelHe: string;
  readonly sefariaRef?: string;
  readonly externalUrl?: string;
  readonly provider?: string;
  readonly sharedCount: number;
  readonly isDirect: boolean;
}

export interface GraphNodeDetailModel {
  readonly nodeId: string;
  readonly kind: GraphNodeKind;
  readonly titleHe: string;
  readonly subtitleHe?: string;
  readonly summaryHe?: string;
  readonly facetLabelHe?: string;
  readonly keywordsHe: readonly string[];
  readonly aliasesHe: readonly string[];
  readonly browseSubtab: TopicSubtab;
  readonly browseQuery: string;
  readonly df: number;
  readonly discourses: readonly GraphNodeDiscourseLink[];
  readonly relatedNodes: readonly GraphNodeRelatedNodeLink[];
  readonly connectedSources: readonly GraphNodeSourceLink[];
  readonly parentSource?: GraphNodeSourceLink;
  readonly isHalachaSynthesis?: boolean;
  readonly halachaWorkHe?: string;
  readonly halachaBridgeTextHe?: string;
  readonly found: boolean;
}

export interface SharedGraphBridgeItem {
  readonly nodeId: string;
  readonly kind: GraphNodeKind;
  readonly labelHe: string;
  readonly sefariaRef?: string;
  readonly externalUrl?: string;
}

export interface PopupGraphContext {
  readonly df: number;
  readonly connectedDiscourses: readonly GraphNodeDiscourseLink[];
  readonly relatedNodes: readonly GraphNodeRelatedNodeLink[];
  readonly connectedSources: readonly GraphNodeSourceLink[];
}

function cleanMaamarId(nodeId: string): string {
  return nodeId.startsWith("maamar:") ? nodeId.slice("maamar:".length) : nodeId;
}

function lookupNode(
  index: CompiledGraphIndex | null,
  nodeId: string,
): GraphNode | undefined {
  if (index === null || nodeId === "") return undefined;
  return (
    index.nodeById.get(nodeId) ??
    index.nodeById.get(`maamar:${nodeId}`) ??
    index.nodeById.get(`topic:${nodeId}`) ??
    index.nodeById.get(`kushya:${nodeId}`) ??
    index.nodeById.get(`mashal:${nodeId}`) ??
    index.nodeById.get(`motif:${nodeId}`)
  );
}

function isTopicPageKind(kind: GraphNodeKind): boolean {
  return (
    kind === "Topic" ||
    kind === "Kushya" ||
    kind === "Mashal" ||
    kind === "HalachaBridge" ||
    kind === "Motif" ||
    kind === "InterpretiveAngle"
  );
}

export function isTopicPageNodeId(nodeId: string, kind?: GraphNodeKind): boolean {
  if (kind !== undefined && isTopicPageKind(kind)) return true;
  return (
    nodeId.startsWith("topic:") ||
    nodeId.startsWith("kushya:") ||
    nodeId.startsWith("mashal:") ||
    nodeId.startsWith("halacha:") ||
    nodeId.startsWith("motif:") ||
    nodeId.startsWith("angle:")
  );
}

function inferKindFromId(nodeId: string): GraphNodeKind {
  if (nodeId.startsWith("topic:")) return "Topic";
  if (nodeId.startsWith("kushya:")) return "Kushya";
  if (nodeId.startsWith("mashal:")) return "Mashal";
  if (nodeId.startsWith("halacha:")) return "HalachaBridge";
  if (nodeId.startsWith("motif:")) return "Motif";
  if (nodeId.startsWith("angle:")) return "InterpretiveAngle";
  if (nodeId.startsWith("work:")) return "Work";
  if (nodeId.startsWith("author:")) return "Author";
  if (nodeId.startsWith("court:")) return "ChassidicCourt";
  if (nodeId.startsWith("maamar:")) return "Maamar";
  return "CanonicalSource";
}

function browseSubtabForKind(kind: GraphNodeKind): TopicSubtab {
  switch (kind) {
    case "Kushya":
      return "questions";
    case "Mashal":
      return "meshalim";
    case "HalachaBridge":
      return "bridges";
    case "Motif":
      return "motifs";
    case "InterpretiveAngle":
      return "expounders";
    case "Topic":
    case "CanonicalSource":
    case "Work":
    case "Author":
    case "ChassidicCourt":
    case "Maamar":
      return "concepts";
  }
}

function collectIncidentEdges(index: CompiledGraphIndex, nodeIdx: number): readonly {
  readonly neighbor: GraphNode;
  readonly kind: GraphEdgeKind;
  readonly segIndex?: number;
}[] {
  const out: {
    readonly neighbor: GraphNode;
    readonly kind: GraphEdgeKind;
    readonly segIndex?: number;
  }[] = [];
  for (const e of index.outgoingByIdx[nodeIdx] ?? []) {
    const n = index.nodes[e.targetIdx];
    if (n !== undefined && n.idx !== nodeIdx) {
      out.push({
        neighbor: n,
        kind: e.kind,
        ...(e.segIndex !== undefined ? { segIndex: e.segIndex } : {}),
      });
    }
  }
  for (const e of index.incomingByIdx[nodeIdx] ?? []) {
    const n = index.nodes[e.sourceIdx];
    if (n !== undefined && n.idx !== nodeIdx) {
      out.push({
        neighbor: n,
        kind: e.kind,
        ...(e.segIndex !== undefined ? { segIndex: e.segIndex } : {}),
      });
    }
  }
  return out;
}

function idfBoost(index: CompiledGraphIndex, df: number): number {
  return Math.log(1 + Math.max(1, index.totalMaamarim) / Math.max(1, df));
}

export interface BuildGraphNodeDetailInput {
  readonly nodeId: string;
  readonly index: CompiledGraphIndex | null;
  readonly topicsDoc: TopicsDocument | null;
  readonly graphDoc: GraphDocument | null;
  readonly collectiveMotifsDoc: CollectiveMotifsDocument | null;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly originMaamar?: Maamar | null;
}

/**
 * Build a complete graph-backed detail model for a Topic, Kushya, Mashal,
 * HalachaBridge, Motif, or InterpretiveAngle node page.
 */
export function buildGraphNodeDetail({
  nodeId,
  index,
  topicsDoc,
  graphDoc,
  collectiveMotifsDoc,
  tocById,
  originMaamar = null,
}: BuildGraphNodeDetailInput): GraphNodeDetailModel {
  const trimmedId = nodeId.trim();
  const graphNode = lookupNode(index, trimmedId);
  const kind: GraphNodeKind = graphNode?.kind ?? inferKindFromId(trimmedId);
  const bareId = trimmedId.includes(":")
    ? trimmedId.slice(trimmedId.indexOf(":") + 1)
    : trimmedId;

  let titleHe = graphNode?.labelHe ?? bareId;
  let subtitleHe: string | undefined;
  let summaryHe: string | undefined;
  let facetLabelHe: string | undefined;
  let keywordsHe: readonly string[] = [];
  let aliasesHe: readonly string[] = [];
  let parentSource: GraphNodeSourceLink | undefined;
  let halachaWorkHe: string | undefined;
  let halachaBridgeTextHe: string | undefined;
  let found = graphNode !== undefined;

  const discourseMap = new Map<string, GraphNodeDiscourseLink>();
  const directSources = new Map<string, GraphNodeSourceLink>();
  const explicitRelatedIds: string[] = [];

  const upsertDiscourse = (entry: GraphNodeDiscourseLink): void => {
    const mid = cleanMaamarId(entry.maamarId);
    if (mid === "") return;
    const te = tocById[mid];
    const prev = discourseMap.get(mid);
    const merged: GraphNodeDiscourseLink = {
      maamarId: mid,
      headerHe: te?.header_he ?? entry.headerHe,
      ...(te?.year_he !== undefined
        ? { yearHe: formatHebrewYearDisplay(te.year_he) }
        : entry.yearHe !== undefined
          ? { yearHe: entry.yearHe }
          : prev?.yearHe !== undefined
            ? { yearHe: prev.yearHe }
            : {}),
      ...(te?.section_id !== undefined
        ? { sectionId: te.section_id }
        : prev?.sectionId !== undefined
          ? { sectionId: prev.sectionId }
          : {}),
      ...(entry.segIndex !== undefined
        ? { segIndex: entry.segIndex }
        : prev?.segIndex !== undefined
          ? { segIndex: prev.segIndex }
          : {}),
      edgeKind: entry.edgeKind !== "occurrence" ? entry.edgeKind : (prev?.edgeKind ?? "occurrence"),
      ...(entry.excerptHe !== undefined && entry.excerptHe !== ""
        ? { excerptHe: entry.excerptHe }
        : prev?.excerptHe !== undefined
          ? { excerptHe: prev.excerptHe }
          : {}),
      ...(entry.noteHe !== undefined && entry.noteHe !== ""
        ? { noteHe: entry.noteHe }
        : prev?.noteHe !== undefined
          ? { noteHe: prev.noteHe }
          : {}),
    };
    discourseMap.set(mid, merged);
  };

  const upsertDirectSource = (src: GraphNodeSourceLink): void => {
    const prev = directSources.get(src.nodeId);
    if (prev === undefined || (!prev.externalUrl && src.externalUrl)) {
      directSources.set(src.nodeId, src);
    }
  };

  // 1. Pull rich metadata from graph_topology.json incident edges
  if (index !== null && graphNode !== undefined) {
    for (const inc of collectIncidentEdges(index, graphNode.idx)) {
      const nb = inc.neighbor;
      if (nb.kind === "Maamar") {
        upsertDiscourse({
          maamarId: cleanMaamarId(nb.id),
          headerHe: nb.labelHe,
          ...(nb.year !== undefined ? { yearHe: formatNumericHebrewYear(nb.year) } : {}),
          ...(inc.segIndex !== undefined ? { segIndex: inc.segIndex } : {}),
          edgeKind: inc.kind,
        });
      } else if (nb.kind === "CanonicalSource" || nb.kind === "Work") {
        const ext = nb.sefariaRef !== undefined ? toSefariaUrl(nb.sefariaRef) : "";
        const srcLink: GraphNodeSourceLink = {
          nodeId: nb.id,
          labelHe: nb.labelHe,
          ...(nb.sefariaRef !== undefined ? { sefariaRef: nb.sefariaRef } : {}),
          ...(ext !== "" ? { externalUrl: ext } : {}),
          sharedCount: 1,
          isDirect: true,
        };
        upsertDirectSource(srcLink);
        if (parentSource === undefined && (kind === "InterpretiveAngle" || kind === "Kushya" || kind === "Motif")) {
          parentSource = srcLink;
        }
      }
    }
  }

  // 2. Enrich by domain index documents
  if (kind === "Topic" && topicsDoc !== null) {
    const topic = topicsDoc.topics.find(
      (t) => t.topic_id === bareId || t.topic_id === trimmedId,
    );
    if (topic !== undefined) {
      found = true;
      titleHe = topic.term_he;
      summaryHe = topic.glossary_definition_he;
      aliasesHe = topic.aliases_he ?? [];
      const facet = topicsDoc.facets.find((f) => f.facet_id === topic.facet_id);
      if (facet !== undefined) {
        facetLabelHe = facet.label_he;
      }
      for (const relId of topic.related_topic_ids ?? []) {
        explicitRelatedIds.push(`topic:${relId}`);
      }
      for (const occ of topic.occurrences) {
        const firstSeg = occ.seg_indices[0];
        upsertDiscourse({
          maamarId: occ.maamar_id,
          headerHe: occ.maamar_id,
          ...(firstSeg !== undefined ? { segIndex: firstSeg } : {}),
          edgeKind: "shares_topic",
          ...(occ.angle_summary_he !== undefined ? { noteHe: occ.angle_summary_he } : {}),
        });
      }
    }
  }

  if (kind === "Kushya" && graphDoc !== null) {
    const km = (graphDoc.kushya_matrix ?? []).find(
      (item) => item.kushya_id === bareId || item.kushya_id === trimmedId,
    );
    if (km !== undefined) {
      found = true;
      titleHe = km.label_he;
      if (km.question_summary_he !== undefined && km.question_summary_he !== "") {
        summaryHe = km.question_summary_he;
      }
      for (const anc of km.anchor_refs ?? []) {
        const ext = toSefariaUrl(anc.sefaria_ref);
        const srcLink: GraphNodeSourceLink = {
          nodeId: `source:${anc.sefaria_ref}`,
          labelHe: anc.display_he || anc.sefaria_ref,
          sefariaRef: anc.sefaria_ref,
          ...(ext !== "" ? { externalUrl: ext } : {}),
          sharedCount: km.occurrences.length,
          isDirect: true,
        };
        upsertDirectSource(srcLink);
        parentSource ??= srcLink;
      }
      for (const occ of km.occurrences) {
        upsertDiscourse({
          maamarId: occ.maamar_id,
          headerHe: occ.title_he,
          ...(occ.year_he !== undefined ? { yearHe: occ.year_he } : {}),
          segIndex: occ.seg_index,
          edgeKind: "raises_kushya",
          ...(occ.kushya_excerpt_he !== undefined ? { excerptHe: occ.kushya_excerpt_he } : {}),
        });
      }
    }
  }

  if (kind === "Mashal" && graphDoc !== null) {
    const ms = (graphDoc.mashal_index ?? []).find(
      (item) => item.mashal_id === bareId || item.mashal_id === trimmedId,
    );
    if (ms !== undefined) {
      found = true;
      titleHe = ms.title_he;
      keywordsHe = ms.keywords_he ?? [];
      for (const occ of ms.occurrences) {
        upsertDiscourse({
          maamarId: occ.maamar_id,
          headerHe: occ.title_he,
          ...(occ.year_he !== undefined ? { yearHe: occ.year_he } : {}),
          segIndex: occ.seg_index,
          edgeKind: "uses_mashal",
          ...(occ.excerpt_he !== undefined ? { excerptHe: occ.excerpt_he } : {}),
        });
      }
    }
  }

  if (kind === "HalachaBridge") {
    const hb = (graphDoc?.halacha_bridge_graph ?? []).find(
      (item) =>
        item.bridge_id === bareId ||
        item.bridge_id === trimmedId ||
        item.halacha_ref === bareId ||
        item.occurrences.some((o) => `halacha:${o.maamar_id}` === trimmedId),
    );
    if (hb !== undefined) {
      found = true;
      titleHe = hb.halacha_display_he ?? hb.halacha_work_he ?? hb.halacha_ref ?? titleHe;
      halachaWorkHe = hb.halacha_work_he;
      subtitleHe = hb.halacha_display_he;
      if (hb.halacha_ref !== undefined && hb.halacha_ref !== "") {
        const ext = toSefariaUrl(hb.halacha_ref);
        const srcLink: GraphNodeSourceLink = {
          nodeId: `source:${hb.halacha_ref}`,
          labelHe: hb.halacha_display_he ?? hb.halacha_ref,
          sefariaRef: hb.halacha_ref,
          ...(ext !== "" ? { externalUrl: ext } : {}),
          sharedCount: hb.occurrences.length,
          isDirect: true,
        };
        upsertDirectSource(srcLink);
        parentSource ??= srcLink;
      }
      for (const occ of hb.occurrences) {
        upsertDiscourse({
          maamarId: occ.maamar_id,
          headerHe: occ.title_he,
          ...(occ.year_he !== undefined ? { yearHe: occ.year_he } : {}),
          segIndex: occ.seg_index,
          edgeKind: "halacha_bridge",
          ...(occ.synthesis_excerpt_he !== undefined ? { excerptHe: occ.synthesis_excerpt_he } : {}),
        });
        if (
          halachaBridgeTextHe === undefined &&
          occ.synthesis_excerpt_he !== undefined &&
          occ.synthesis_excerpt_he !== ""
        ) {
          halachaBridgeTextHe = occ.synthesis_excerpt_he;
        }
      }
    }
    if (
      originMaamar !== null &&
      trimmedId === `halacha:${originMaamar.maamar_id}`
    ) {
      const mavoBridge = originMaamar.mavo?.core_yesod?.halacha_to_chassidus_bridge;
      if (mavoBridge !== undefined && mavoBridge !== null) {
        found = true;
        if (mavoBridge.halachic_topic_he) titleHe = mavoBridge.halachic_topic_he;
        if (mavoBridge.source_ref_he) subtitleHe = mavoBridge.source_ref_he;
        if (mavoBridge.conceptual_translation_he) {
          summaryHe = mavoBridge.conceptual_translation_he;
          halachaBridgeTextHe = mavoBridge.conceptual_translation_he;
        }
        upsertDiscourse({
          maamarId: originMaamar.maamar_id,
          headerHe: originMaamar.title.header_he,
          yearHe: originMaamar.year.hebrew,
          edgeKind: "halacha_bridge",
          ...(mavoBridge.conceptual_translation_he !== undefined
            ? { noteHe: mavoBridge.conceptual_translation_he }
            : {}),
        });
      }
    }
  }

  if (kind === "Motif" && collectiveMotifsDoc !== null) {
    const motif = collectiveMotifsDoc.motifs.find(
      (m) => m.motif_id === bareId || m.motif_id === trimmedId,
    );
    if (motif !== undefined) {
      found = true;
      titleHe = motif.title_he || motif.motif_id;
      if (motif.base_locus_ref !== undefined && motif.base_locus_ref !== "") {
        const ext = toSefariaUrl(motif.base_locus_ref);
        const srcLink: GraphNodeSourceLink = {
          nodeId: `source:${motif.base_locus_ref}`,
          labelHe: motif.base_locus_he ?? motif.base_locus_ref,
          sefariaRef: motif.base_locus_ref,
          ...(ext !== "" ? { externalUrl: ext } : {}),
          sharedCount: motif.witnesses.length,
          isDirect: true,
        };
        upsertDirectSource(srcLink);
        parentSource = srcLink;
      }
      for (const w of motif.witnesses) {
        const wRef = w.sefaria_ref ?? "";
        const ext = toSefariaUrl(wRef, w.source_url ?? w.sefaria_url);
        upsertDirectSource({
          nodeId: `source:${wRef || w.work_he}`,
          labelHe: w.display_ref_he || w.work_he || wRef,
          ...(wRef !== "" ? { sefariaRef: wRef } : {}),
          ...(ext !== "" ? { externalUrl: ext } : {}),
          ...(w.source_provider !== undefined ? { provider: w.source_provider } : {}),
          sharedCount: 1,
          isDirect: true,
        });
      }
      for (const sm of motif.occurrences) {
        upsertDiscourse({
          maamarId: sm.maamar_id,
          headerHe: sm.maamar_header_he,
          yearHe: sm.year_he,
          segIndex: sm.seg_index,
          edgeKind: "shares_motif",
          ...(sm.anchor_exact_he !== undefined ? { excerptHe: sm.anchor_exact_he } : {}),
        });
      }
    }
  }

  if (kind === "InterpretiveAngle" && graphDoc !== null) {
    // Node id format: `angle:<base_ref>#<angle_id>`
    const hashIdx = bareId.indexOf("#");
    const targetBaseRef = hashIdx >= 0 ? bareId.slice(0, hashIdx) : "";
    const targetAngleId = hashIdx >= 0 ? bareId.slice(hashIdx + 1) : bareId;
    for (const exp of graphDoc.citation_expounder_graph ?? []) {
      if (targetBaseRef !== "" && exp.base_ref !== targetBaseRef) continue;
      const ang = exp.angles.find((a) => a.angle_id === targetAngleId);
      if (ang === undefined) continue;
      found = true;
      titleHe = ang.angle_label_he;
      subtitleHe = exp.display_he;
      const ext = toSefariaUrl(exp.base_ref);
      const srcLink: GraphNodeSourceLink = {
        nodeId: `source:${exp.base_ref}`,
        labelHe: exp.display_he,
        sefariaRef: exp.base_ref,
        ...(ext !== "" ? { externalUrl: ext } : {}),
        sharedCount: ang.sm_occurrences.length,
        isDirect: true,
      };
      parentSource = srcLink;
      upsertDirectSource(srcLink);
      for (const occ of ang.sm_occurrences) {
        upsertDiscourse({
          maamarId: occ.maamar_id,
          headerHe: occ.maamar_id,
          segIndex: occ.seg_index,
          edgeKind: "reinterprets_or_supports",
        });
      }
      break;
    }
  }

  // 3. Compute 1–2 hop related nodes & shared sources from the graph topology via connected discourses
  const relatedAcc = new Map<
    string,
    {
      readonly node: GraphNode;
      sharedCount: number;
      viaLabelHe?: string;
    }
  >();
  const sharedSourceAcc = new Map<
    string,
    {
      readonly node: GraphNode;
      sharedCount: number;
    }
  >();

  if (index !== null) {
    const seedMaamarIds = new Set<string>(discourseMap.keys());
    for (const relId of explicitRelatedIds) {
      const rn = lookupNode(index, relId);
      if (rn !== undefined && rn.id !== graphNode?.id) {
        relatedAcc.set(rn.id, { node: rn, sharedCount: 1 });
      }
    }

    for (const mid of seedMaamarIds) {
      const mNode = lookupNode(index, mid);
      if (mNode === undefined) continue;
      for (const inc of collectIncidentEdges(index, mNode.idx)) {
        const nb = inc.neighbor;
        if (nb.id === graphNode?.id || nb.id === trimmedId) continue;
        if (isTopicPageKind(nb.kind)) {
          const prev = relatedAcc.get(nb.id);
          if (prev !== undefined) {
            prev.sharedCount += 1;
          } else {
            relatedAcc.set(nb.id, {
              node: nb,
              sharedCount: 1,
              viaLabelHe: tocById[mid]?.header_he ?? mNode.labelHe,
            });
          }
        } else if (nb.kind === "CanonicalSource" || nb.kind === "Work") {
          if (directSources.has(nb.id)) continue;
          const prev = sharedSourceAcc.get(nb.id);
          if (prev !== undefined) {
            prev.sharedCount += 1;
          } else {
            sharedSourceAcc.set(nb.id, { node: nb, sharedCount: 1 });
          }
        }
      }
    }
  }

  // Fallback explicit related topics if graph topology didn't include them
  if (topicsDoc !== null) {
    for (const relId of explicitRelatedIds) {
      if (relatedAcc.has(relId)) continue;
      const bareRel = relId.startsWith("topic:") ? relId.slice("topic:".length) : relId;
      const t = topicsDoc.topics.find((x) => x.topic_id === bareRel);
      if (t !== undefined) {
        relatedAcc.set(relId, {
          node: {
            idx: -1,
            id: relId,
            kind: "Topic",
            labelHe: t.term_he,
            df: Math.max(1, t.occurrences.length),
            centrality: 0,
          },
          sharedCount: 1,
        });
      }
    }
  }

  const relatedNodes: GraphNodeRelatedNodeLink[] = [...relatedAcc.values()]
    .map(({ node, sharedCount, viaLabelHe }) => {
      const score = sharedCount * (index !== null ? idfBoost(index, node.df) : 1);
      return {
        nodeId: node.id,
        kind: node.kind,
        labelHe: node.labelHe,
        sharedCount,
        ...(viaLabelHe !== undefined ? { viaLabelHe } : {}),
        score: Number(score.toFixed(3)),
      };
    })
    .sort((a, b) => {
      const diff = b.score - a.score;
      return diff !== 0 ? diff : b.sharedCount - a.sharedCount;
    })
    .slice(0, 18);

  const sharedSources: GraphNodeSourceLink[] = [...sharedSourceAcc.values()]
    .map(({ node, sharedCount }) => {
      const ext = node.sefariaRef !== undefined ? toSefariaUrl(node.sefariaRef) : "";
      return {
        nodeId: node.id,
        labelHe: node.labelHe,
        ...(node.sefariaRef !== undefined ? { sefariaRef: node.sefariaRef } : {}),
        ...(ext !== "" ? { externalUrl: ext } : {}),
        sharedCount,
        isDirect: false,
      };
    })
    .sort((a, b) => {
      const diff = b.sharedCount - a.sharedCount;
      return diff !== 0 ? diff : a.labelHe.localeCompare(b.labelHe, "he");
    })
    .slice(0, 12);

  const connectedSources: GraphNodeSourceLink[] = [
    ...directSources.values(),
    ...sharedSources,
  ];

  const discourses = [...discourseMap.values()].sort((a, b) => {
    const ya = tocById[a.maamarId]?.year_numeric ?? 0;
    const yb = tocById[b.maamarId]?.year_numeric ?? 0;
    if (ya !== yb) return ya - yb;
    return a.headerHe.localeCompare(b.headerHe, "he");
  });

  return {
    nodeId: trimmedId,
    kind,
    titleHe,
    ...(subtitleHe !== undefined && subtitleHe !== "" ? { subtitleHe } : {}),
    ...(summaryHe !== undefined && summaryHe !== "" ? { summaryHe } : {}),
    ...(facetLabelHe !== undefined && facetLabelHe !== "" ? { facetLabelHe } : {}),
    keywordsHe,
    aliasesHe,
    browseSubtab: browseSubtabForKind(kind),
    browseQuery: titleHe,
    df: Math.max(graphNode?.df ?? 0, discourses.length),
    discourses,
    relatedNodes,
    connectedSources,
    ...(parentSource !== undefined ? { parentSource } : {}),
    ...(kind === "HalachaBridge" ? { isHalachaSynthesis: true } : {}),
    ...(halachaWorkHe !== undefined ? { halachaWorkHe } : {}),
    ...(halachaBridgeTextHe !== undefined ? { halachaBridgeTextHe } : {}),
    found,
  };
}

/**
 * Find shared graph neighbors (topics, kushyos, meshalim, motifs, classical sources)
 * between two discourses to explain their connection inside the Compass popup.
 */
export function findSharedGraphBridgesBetweenMaamarim(
  index: CompiledGraphIndex | null,
  maamarAId: string,
  maamarBId: string,
  limit = 6,
): readonly SharedGraphBridgeItem[] {
  if (index === null || !maamarAId || !maamarBId || maamarAId === maamarBId) {
    return [];
  }
  const nodeA = lookupNode(index, maamarAId);
  const nodeB = lookupNode(index, maamarBId);
  if (nodeA === undefined || nodeB === undefined) return [];

  const neighborsA = new Set<number>();
  for (const inc of collectIncidentEdges(index, nodeA.idx)) {
    neighborsA.add(inc.neighbor.idx);
  }

  const shared: { readonly node: GraphNode; readonly score: number }[] = [];
  const seen = new Set<number>();
  for (const inc of collectIncidentEdges(index, nodeB.idx)) {
    const nb = inc.neighbor;
    if (nb.idx === nodeA.idx || nb.idx === nodeB.idx) continue;
    if (!neighborsA.has(nb.idx) || seen.has(nb.idx)) continue;
    if (nb.kind === "Maamar") continue;
    seen.add(nb.idx);
    shared.push({ node: nb, score: idfBoost(index, nb.df) });
  }

  return shared
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map(({ node }) => {
      const ext = node.sefariaRef !== undefined ? toSefariaUrl(node.sefariaRef) : "";
      return {
        nodeId: node.id,
        kind: node.kind,
        labelHe: node.labelHe,
        ...(node.sefariaRef !== undefined ? { sefariaRef: node.sefariaRef } : {}),
        ...(ext !== "" ? { externalUrl: ext } : {}),
      };
    });
}

/**
 * Summarize direct graph connections for a `CanonicalSource`, `Work`, `Author`,
 * or `ChassidicCourt` node inside the Compass citation-like popup.
 */
export function getPopupGraphContext(
  index: CompiledGraphIndex | null,
  nodeId: string,
  currentMaamarId: string,
  tocById: Readonly<Record<string, TocEntry>>,
): PopupGraphContext {
  const empty: PopupGraphContext = {
    df: 0,
    connectedDiscourses: [],
    relatedNodes: [],
    connectedSources: [],
  };
  if (index === null || !nodeId) return empty;
  const node = lookupNode(index, nodeId);
  if (node === undefined) return empty;

  const discourses: GraphNodeDiscourseLink[] = [];
  const seenMids = new Set<string>([cleanMaamarId(currentMaamarId)]);
  const relatedNodes: GraphNodeRelatedNodeLink[] = [];
  const connectedSources: GraphNodeSourceLink[] = [];
  const seenRel = new Set<string>();
  const seenSrc = new Set<string>();

  for (const inc of collectIncidentEdges(index, node.idx)) {
    const nb = inc.neighbor;
    if (nb.kind === "Maamar") {
      const mid = cleanMaamarId(nb.id);
      if (seenMids.has(mid)) continue;
      seenMids.add(mid);
      const te = tocById[mid];
      discourses.push({
        maamarId: mid,
        headerHe: te?.header_he ?? nb.labelHe,
        ...(te?.year_he !== undefined
          ? { yearHe: formatHebrewYearDisplay(te.year_he) }
          : nb.year !== undefined
            ? { yearHe: formatNumericHebrewYear(nb.year) }
            : {}),
        ...(inc.segIndex !== undefined ? { segIndex: inc.segIndex } : {}),
        edgeKind: inc.kind,
      });
    } else if (isTopicPageKind(nb.kind)) {
      if (seenRel.has(nb.id)) continue;
      seenRel.add(nb.id);
      relatedNodes.push({
        nodeId: nb.id,
        kind: nb.kind,
        labelHe: nb.labelHe,
        sharedCount: 1,
        score: idfBoost(index, nb.df),
      });
    } else if (nb.kind === "CanonicalSource" || nb.kind === "Work") {
      if (seenSrc.has(nb.id)) continue;
      seenSrc.add(nb.id);
      const ext = nb.sefariaRef !== undefined ? toSefariaUrl(nb.sefariaRef) : "";
      connectedSources.push({
        nodeId: nb.id,
        labelHe: nb.labelHe,
        ...(nb.sefariaRef !== undefined ? { sefariaRef: nb.sefariaRef } : {}),
        ...(ext !== "" ? { externalUrl: ext } : {}),
        sharedCount: 1,
        isDirect: true,
      });
    }
  }

  return {
    df: Math.max(node.df, discourses.length + (seenMids.has(cleanMaamarId(currentMaamarId)) ? 1 : 0)),
    connectedDiscourses: discourses.slice(0, 6),
    relatedNodes: relatedNodes.sort((a, b) => b.score - a.score).slice(0, 5),
    connectedSources: connectedSources.slice(0, 5),
  };
}
