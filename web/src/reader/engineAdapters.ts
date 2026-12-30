import type { NumberedCitation } from "./makorSegments.ts";
import type { BlueprintStageKind, BlueprintStageNode } from "../components/reader/ArgumentBlueprint.tsx";
import { getDisplaySegmentText, intToGematria } from "../utils/format.ts";
import { compute3ConsChecksum, resolveWordSpanInText, type BlueprintMoveSpec } from "./blueprintDomMapper.ts";
import type { ConnectedBacklinkItem } from "../components/reader/BacklinksFooter.tsx";
import type { CompassNodeItem, CompassQuadrantsData } from "../components/reader/CompassEgoGraph.tsx";
import type { DiyukAlignmentView } from "../components/reader/DiyukWordDiff.tsx";
import type { SanitizedLexiconEntry } from "../components/reader/WordLookupPopover.tsx";
import type {
  GenealogyTreeNodeView,
  SciteReverseSourceItem,
  ShortestPathBridgeRoute,
} from "../components/views/GraphExplorerPanel.tsx";
import { HEBREW_COMBINING_MARK_CLASS_SOURCE } from "../../hebrew-text.ts";
import { matchesQuery } from "../../search-matcher.ts";
import { formatHebrewYearDisplay,
  formatNumericHebrewYear, formatRefUi } from "../i18n/strings.ts";
import {
  buildDisputationPairs,
  CANONICAL_SOURCE_CATEGORIES,
  classifyCitationGirsaVariant,
  extractMaamarCorrespondences,
  getSourceCategoryMeta,
  groupExpoundersV2,
  isImplicitAllusionCitation,
  isLiturgyCitation,
  LITURGY_CATEGORY_META,
  partitionCitationsByImplicitTier,
  resolveCitationChronologyTier,
  shouldDisplayCitationAtLens,
  sortSourceCategories,
  type CorrespondenceCardModel,
  type DisputationPair,
  type ExpoundersV2Grouped,
  type GirsaVariantClassification,
  type Phase2Citation,
  type Phase2ExpoundingSource,
  type Phase2Maamar,
  type SourceCategoryMeta,
} from "../lib/apparatusV2.ts";
import {
  bucketGroupRowsByEra,
  buildCrossYearMatrixFromMaamarim,
  compileCrossYearMatrix,
  diffGroupCitationAnchors,
  filterCrossYearGroups,
  getCrossYearSiblingsForMaamar,
  HISTORICAL_ERA_BANDS,
  type CompiledCrossYearMatrix,
  type CrossYearEraBucket,
  type CrossYearFilterOptions,
  type CrossYearGroup,
  type CrossYearSiblingsSummary,
} from "../lib/crossYearMatrix.ts";
import {
  classifyGirsaVariantKind,
  diffQuoteAgainstSource,
  type GirsaVariantContext,
} from "../lib/diyukDiff.ts";
import {
  buildCompassEgoGraph,
  buildLineageTriadGenealogyRoots,
  buildMaamarArgumentBlueprint,
  compileGraphTopology,
  findIdfShortestPaths,
  formatGenealogyTierTag,
  GENEALOGY_TIER_LABELS_HE,
  getMaamarIncomingBacklinks,
  SCITE_INTENT_LABELS,
  type CompiledGraphIndex,
  type CompassNeighborItem,
  type GraphEdgeKind,
  type GraphNodeKind,
} from "../lib/graphQuery.ts";
import { isTopicPageNodeId } from "../lib/graphNodeDetail.ts";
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
  Parallel,
  ReadingLensLevel,
  SharedStandoffPack,
  TocEntry,
  WordLookupTarget,
} from "../types/corpus.ts";
import {
  isSourceTextUnavailable,
  normalizeExternalUrl,
  stripNikudStr,
  toSefariaUrl,
  truncateAtWordBoundary,
} from "../utils/format.ts";

export type GraphTopologyPayload = unknown;
export type CrossYearMatrixPayload = unknown;

const compiledTopologyCache = new WeakMap<object, CompiledGraphIndex>();
const compiledCrossYearCache = new WeakMap<object, CompiledCrossYearMatrix>();

export function getCompiledTopology(rawDoc: unknown): CompiledGraphIndex | null {
  if (typeof rawDoc !== "object" || rawDoc === null) return null;
  const cached = compiledTopologyCache.get(rawDoc);
  if (cached !== undefined) return cached;
  const compiled = compileGraphTopology(rawDoc);
  if (compiled.nodes.length === 0) return null;
  compiledTopologyCache.set(rawDoc, compiled);
  return compiled;
}

export function getCompiledCrossYearMatrix(
  rawDoc: unknown,
  fallbackMaamarim?: readonly Maamar[],
): CompiledCrossYearMatrix {
  if (typeof rawDoc === "object" && rawDoc !== null) {
    const cached = compiledCrossYearCache.get(rawDoc);
    if (cached !== undefined) return cached;
    const compiled = compileCrossYearMatrix(rawDoc);
    if (compiled.groups.length > 0) {
      compiledCrossYearCache.set(rawDoc, compiled);
      return compiled;
    }
  }
  if (fallbackMaamarim !== undefined && fallbackMaamarim.length >= 2) {
    return buildCrossYearMatrixFromMaamarim(fallbackMaamarim);
  }
  return compileCrossYearMatrix(null);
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

export interface DiyukAlignmentWithVariant extends DiyukAlignmentView {
  readonly girsaClassification: GirsaVariantClassification | null;
}

export function buildDiyukWordAlignmentWithVariant(
  quoteHe: string,
  sourceHe: string,
  context?: GirsaVariantContext,
  quoteSpans?: readonly (readonly [number, number])[] | null,
): DiyukAlignmentWithVariant {
  const diff = diffQuoteAgainstSource(quoteHe, sourceHe, {
    ...(quoteSpans !== undefined && quoteSpans !== null && quoteSpans.length > 0
      ? { quoteSpans, focusOnQuoteSpans: true }
      : {}),
    trimLongSourceContext: true,
    contextTokens: 3,
  });
  const girsaClassification = classifyGirsaVariantKind(diff, context);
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
    girsaClassification,
  };
}

export function buildDiyukWordAlignment(
  quoteHe: string,
  sourceHe: string,
): DiyukAlignmentView {
  const { quoteTokens, sourceTokens } = buildDiyukWordAlignmentWithVariant(
    quoteHe,
    sourceHe,
  );
  return { quoteTokens, sourceTokens };
}

export function collectMaamarBlueprintMoves(
  maamar: Maamar,
): readonly BlueprintMoveSpec[] {
  const bp = buildMaamarArgumentBlueprint(maamar);
  const stageBySeg = new Map<number, BlueprintStageKind>();
  const summaryBySeg = new Map<number, string>();
  for (const node of bp.nodes) {
    const st: BlueprintStageKind =
      node.stage === "mashal_makor" ? "mashal" : node.stage;
    stageBySeg.set(node.segIndex, st);
    summaryBySeg.set(node.segIndex, node.summaryHe);
  }

  const out: BlueprintMoveSpec[] = [];
  let lastKushyaStepId: string | undefined;

  for (const seg of maamar.segments) {
    if (seg.discourse_role === "year_header" && seg.source_raw.length < 40) {
      continue;
    }
    if (seg.blueprint_moves !== undefined && seg.blueprint_moves.length > 0) {
      for (const mv of seg.blueprint_moves) {
        if (mv.stage === "kushya") {
          lastKushyaStepId = mv.step_id;
        }
        out.push(mv);
      }
      continue;
    }

    const wordMatches: { readonly start: number; readonly end: number; readonly word: string }[] = [];
    const re = /\S+/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(seg.source_raw)) !== null) {
      wordMatches.push({ start: m.index, end: m.index + m[0].length, word: m[0] });
    }
    if (wordMatches.length === 0) continue;

    const subs = seg.editorial?.sub_segments;
    const baseStage = stageBySeg.get(seg.seg_index) ?? "yesod";
    const gSeg = intToGematria(seg.seg_index);

    if (subs !== undefined && subs.length >= 2) {
      let mIdx = 0;
      for (const sub of subs) {
        const subIdxs: number[] = [];
        for (let wi = 0; wi < wordMatches.length; wi++) {
          const wt = wordMatches[wi];
          if (wt && wt.start >= sub.raw_start && wt.end <= sub.raw_end) {
            subIdxs.push(wi);
          }
        }
        const firstWi = subIdxs[0];
        const lastWi = subIdxs[subIdxs.length - 1];
        if (firstWi === undefined || lastWi === undefined) continue;
        mIdx++;
        const w0 = firstWi;
        const w1 = lastWi + 1;
        const pEnd = Math.min(w1, w0 + 14);
        const stepId = `p${String(seg.seg_index)}-m${String(mIdx)}`;
        const subStage: BlueprintStageKind =
          mIdx === 1 && baseStage === "kushya"
            ? "kushya"
            : mIdx >= 2 && baseStage === "kushya"
              ? "yesod"
              : baseStage;
        if (subStage === "kushya") lastKushyaStepId = stepId;
        const phraseWords = wordMatches.slice(w0, pEnd).map((x) => x.word);
        const extentWords = wordMatches.slice(w0, w1).map((x) => x.word);
        out.push({
          step_id: stepId,
          seg_index: seg.seg_index,
          move_index: mIdx,
          sub_label_he: `${gSeg}.${String(mIdx)}`,
          stage: subStage,
          summary_he: sub.step_he ?? summaryBySeg.get(seg.seg_index) ?? phraseWords.slice(0, 8).join(" "),
          phrase_span: {
            word_range: [w0, pEnd],
            checksum_3cons: compute3ConsChecksum(phraseWords),
          },
          extent_span: {
            word_range: [w0, w1],
            checksum_3cons: compute3ConsChecksum(extentWords),
          },
          ...((subStage === "yesod" || subStage === "tirutz") && lastKushyaStepId !== undefined
            ? { resolves_step_id: lastKushyaStepId }
            : {}),
        });
      }
      if (mIdx > 0) continue;
    }

    const stepId = `p${String(seg.seg_index)}-m1`;
    if (baseStage === "kushya") lastKushyaStepId = stepId;
    const pEnd = Math.min(wordMatches.length, 14);
    const phraseWords = wordMatches.slice(0, pEnd).map((x) => x.word);
    const allWords = wordMatches.map((x) => x.word);
    out.push({
      step_id: stepId,
      seg_index: seg.seg_index,
      move_index: 1,
      sub_label_he: gSeg,
      stage: baseStage,
      summary_he: summaryBySeg.get(seg.seg_index) ?? seg.step_he ?? phraseWords.slice(0, 8).join(" "),
      phrase_span: {
        word_range: [0, pEnd],
        checksum_3cons: compute3ConsChecksum(phraseWords),
      },
      extent_span: {
        word_range: [0, wordMatches.length],
        checksum_3cons: compute3ConsChecksum(allWords),
      },
      ...((baseStage === "yesod" || baseStage === "tirutz") && lastKushyaStepId !== undefined
        ? { resolves_step_id: lastKushyaStepId }
        : {}),
    });
  }
  return out;
}

export function buildMaamarBlueprintNodes(
  maamar: Maamar,
): readonly BlueprintStageNode[] {
  const bp = buildMaamarArgumentBlueprint(maamar);
  const kushyaBySeg = new Map<number, string>();
  for (const node of bp.nodes) {
    const pk = node.raisedKushyaIds[0] ?? node.resolvesKushyaIds[0];
    if (pk !== undefined) kushyaBySeg.set(node.segIndex, pk);
  }
  const segByIdx = new Map(maamar.segments.map((s) => [s.seg_index, s]));
  const moves = collectMaamarBlueprintMoves(maamar);

  return moves.slice(0, 14).map((mv) => {
    const stage = ((): BlueprintStageKind => {
      switch (mv.stage) {
        case "opening":
        case "kushya":
        case "mashal":
        case "yesod":
        case "tirutz":
        case "avodah":
          return mv.stage;
        default:
          return "yesod";
      }
    })();
    const seg = segByIdx.get(mv.seg_index);
    const resolvedSlice =
      seg !== undefined
        ? resolveWordSpanInText(getDisplaySegmentText(seg, true), mv.phrase_span)
        : null;
    const primaryKushya = kushyaBySeg.get(mv.seg_index);
    return {
      id: mv.step_id,
      stepId: mv.step_id,
      moveIndex: mv.move_index,
      subLabelHe: mv.sub_label_he,
      stage,
      segIndex: mv.seg_index,
      summaryHe: mv.summary_he,
      snippetHe: resolvedSlice?.textSlice ?? mv.summary_he,
      moveSpec: mv,
      ...(mv.resolves_step_id !== undefined ? { resolvesStepId: mv.resolves_step_id } : {}),
      ...(primaryKushya !== undefined ? { kushyaId: primaryKushya } : {}),
      ...((mv.linked_parallel_ids?.length ?? 0) > 0
        ? { linkedParallelCount: mv.linked_parallel_ids?.length ?? 0 }
        : {}),
      ...((mv.linked_citation_ids?.length ?? 0) > 0
        ? { linkedCitationCount: mv.linked_citation_ids?.length ?? 0 }
        : {}),
      ...((mv.sugya_dossier_ids?.length ?? 0) > 0
        ? { sugyaDossierCount: mv.sugya_dossier_ids?.length ?? 0 }
        : {}),
    };
  });
}

function extractSegmentSnippet(
  maamar: Maamar,
  segIndex: number | undefined,
  maxLen = 220,
): string | undefined {
  if (segIndex === undefined || segIndex <= 0) return undefined;
  const seg = maamar.segments.find((s) => s.seg_index === segIndex);
  if (seg === undefined) return undefined;
  const text = getDisplaySegmentText(seg, true).trim();
  if (text === "") return undefined;
  return truncateAtWordBoundary(text, maxLen);
}

function normMatchText(s: string | undefined): string {
  return stripNikudStr(s ?? "")
    .replace(/["״׳'’.,:;()\-–—]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

function mapCompassNeighborToUi(
  nb: CompassNeighborItem,
  maamar: Maamar,
  tocById: Readonly<Record<string, TocEntry>>,
  buildMaamarUrl?: AppBridgeActions["buildMaamarUrl"],
  buildTopicNodeUrl?: AppBridgeActions["buildTopicNodeUrl"],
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

  // Match citation / parallel / self_ref in the current maamar for rich fragment & verified URL
  let matchedCit = nb.sefariaRef
    ? (maamar.citations ?? []).find((c) => c.sefaria_ref === nb.sefariaRef)
    : undefined;
  if (matchedCit === undefined && nb.nodeKind === "CanonicalSource") {
    const nbNorm = normMatchText(nb.labelHe);
    if (nbNorm !== "") {
      matchedCit = (maamar.citations ?? []).find(
        (c) => normMatchText(c.display_ref_he) === nbNorm,
      );
    }
  }
  if (matchedCit === undefined && nb.nodeKind === "Work") {
    const nbNorm = normMatchText(nb.labelHe);
    if (nbNorm.length >= 2) {
      matchedCit = (maamar.citations ?? []).find(
        (c) =>
          normMatchText(c.display_ref_he).includes(nbNorm) ||
          normMatchText(c.sefaria_ref).includes(nbNorm),
      );
    }
  }

  let matchedPar = nb.sefariaRef
    ? (maamar.parallels ?? []).find((p) => p.sefaria_ref === nb.sefariaRef)
    : undefined;
  if (matchedPar === undefined && (nb.nodeKind === "Work" || nb.nodeKind === "CanonicalSource")) {
    const nbNorm = normMatchText(nb.labelHe);
    if (nbNorm.length >= 2) {
      matchedPar = (maamar.parallels ?? []).find(
        (p) =>
          normMatchText(p.target_work.sefer_he).includes(nbNorm) ||
          normMatchText(p.display_ref_he).includes(nbNorm),
      );
    }
  }

  const matchedSelfRef =
    te !== undefined
      ? (maamar.self_refs ?? []).find((sr) => sr.target_maamar_id === cleanMid)
      : undefined;

  const isUnavailable =
    matchedCit !== undefined ? isSourceTextUnavailable(matchedCit) : false;

  let externalUrl: string | undefined;
  let sourceProvider: string | undefined;
  if (te === undefined) {
    if (matchedCit !== undefined) {
      const explicit = normalizeExternalUrl(matchedCit.source_url ?? matchedCit.sefaria_url);
      if (explicit !== "") externalUrl = explicit;
      sourceProvider = matchedCit.source_provider ?? undefined;
    } else if (matchedPar !== undefined) {
      const explicit = normalizeExternalUrl(matchedPar.sefaria_url ?? matchedPar.source_url);
      if (explicit !== "") externalUrl = explicit;
      sourceProvider = matchedPar.source_provider;
    } else if (nb.sefariaRef !== undefined && nb.sefariaRef !== "") {
      const computed = toSefariaUrl(nb.sefariaRef);
      if (computed !== "") externalUrl = computed;
    }
  }

  const fragmentHe =
    matchedCit !== undefined
      ? isUnavailable
        ? (matchedCit.source_anchor?.exact_text ?? "").trim() || undefined
        : truncateAtWordBoundary(matchedCit.canonical_excerpt_he, 280) || undefined
      : matchedPar !== undefined
        ? truncateAtWordBoundary(
            matchedPar.target_excerpt_he ?? matchedPar.one_line_note_he ?? matchedPar.footnote_he,
            280,
          ) || undefined
        : matchedSelfRef !== undefined
          ? truncateAtWordBoundary(
              matchedSelfRef.target_excerpt_he ?? matchedSelfRef.target_summary_he,
              240,
            ) || undefined
          : extractSegmentSnippet(maamar, nb.segIndex, 220);

  const biurNoteHe =
    matchedCit?.biur_note_he?.trim() ||
    matchedPar?.one_line_note_he?.trim() ||
    matchedPar?.footnote_he?.trim() ||
    undefined;

  const isBottomTopicNode =
    nb.quadrant === "bottom" &&
    nb.nodeKind !== "Maamar" &&
    isTopicPageNodeId(nb.nodeId, nb.nodeKind);

  const topicPageHref = isBottomTopicNode
    ? buildTopicNodeUrl?.(nb.nodeId, maamar.maamar_id) ??
      `/topics/node?id=${encodeURIComponent(nb.nodeId)}&from=${encodeURIComponent(maamar.maamar_id)}`
    : undefined;

  const effectiveSeg =
    nb.segIndex ?? matchedCit?.seg_index ?? matchedPar?.seg_index ?? matchedSelfRef?.seg_index;

  const nodeKind: GraphNodeKind = nb.nodeKind;
  const edgeKindName: GraphEdgeKind = nb.edgeKind;

  return {
    id: nb.nodeId,
    labelHe: te?.header_he ?? nb.labelHe,
    ...(te?.year_he !== undefined
      ? { subLabelHe: formatHebrewYearDisplay(te.year_he) }
      : nb.year !== undefined
        ? { subLabelHe: formatNumericHebrewYear(nb.year) }
        : {}),
    quadrant: nb.quadrant,
    nodeKind,
    edgeKindName,
    edgeKind: nb.strokeStyle === "solid" ? "verified" : "inferred",
    ...(internalHref !== undefined ? { internalHref } : {}),
    ...(externalUrl !== undefined ? { externalUrl } : {}),
    ...(topicPageHref !== undefined ? { topicPageHref } : {}),
    ...(nb.sefariaRef !== undefined ? { sefariaRef: nb.sefariaRef } : {}),
    ...(sourceProvider !== undefined ? { provider: sourceProvider } : {}),
    ...(isUnavailable ? { isUnavailable: true } : {}),
    ...(fragmentHe !== undefined ? { fragmentHe } : {}),
    ...(biurNoteHe !== undefined ? { biurNoteHe } : {}),
    ...(matchedCit !== undefined ? { matchedCitationId: matchedCit.citation_id } : {}),
    ...(matchedPar !== undefined ? { matchedParallelId: matchedPar.parallel_id } : {}),
    ...(matchedSelfRef !== undefined ? { matchedSelfRefId: matchedSelfRef.self_ref_id } : {}),
    ...(effectiveSeg !== undefined ? { targetSegIndex: effectiveSeg } : {}),
    ...(te !== undefined
      ? { targetMaamarId: cleanMid }
      : {}),
  };
}

export function buildCompassQuadrants(
  maamar: Maamar,
  tocById: Readonly<Record<string, TocEntry>>,
  graphDoc: GraphDocument | null,
  topologyDoc: unknown,
  buildMaamarUrl?: AppBridgeActions["buildMaamarUrl"],
  buildTopicNodeUrl?: AppBridgeActions["buildTopicNodeUrl"],
): CompassQuadrantsData {
  const compiled =
    getCompiledTopology(topologyDoc) ??
    compileGraphTopology({ nodes: [], edges: [] });
  const ego = buildCompassEgoGraph(compiled, maamar.maamar_id, {
    maamar,
    maxPerQuadrant: 8,
  });

  const topRoots = ego.top.map((n) =>
    mapCompassNeighborToUi(n, maamar, tocById, buildMaamarUrl, buildTopicNodeUrl),
  );
  const rightPredecessors = [
    ...ego.right.map((n) =>
      mapCompassNeighborToUi(n, maamar, tocById, buildMaamarUrl, buildTopicNodeUrl),
    ),
  ];
  const leftEvolutions = [
    ...ego.left.map((n) =>
      mapCompassNeighborToUi(n, maamar, tocById, buildMaamarUrl, buildTopicNodeUrl),
    ),
  ];
  const bottomConcepts = [
    ...ego.bottom.map((n) =>
      mapCompassNeighborToUi(n, maamar, tocById, buildMaamarUrl, buildTopicNodeUrl),
    ),
  ];

  // Enrich from section siblings & graph.json if topology shard wasn't loaded yet
  if (compiled.nodes.length === 0) {
    for (const entry of Object.values(tocById)) {
      if (entry.maamar_id === maamar.maamar_id || entry.section_id !== maamar.section_id) {
        continue;
      }
      const href = buildMaamarUrl?.(entry.maamar_id) ?? `/maamar/${entry.maamar_id}`;
      const isEarlier = (entry.year_numeric ?? 0) < maamar.year.numeric;
      const item: CompassNodeItem = {
        id: `sib-${entry.maamar_id}`,
        labelHe: entry.header_he,
        subLabelHe: formatHebrewYearDisplay(entry.year_he ?? ""),
        quadrant: isEarlier ? "right" : "left",
        nodeKind: "Maamar",
        edgeKindName: "cross_year_evolution",
        edgeKind: "inferred",
        internalHref: href,
        targetMaamarId: entry.maamar_id,
        targetSegIndex: null,
      };
      if (isEarlier && rightPredecessors.length < 6) {
        rightPredecessors.push(item);
      } else if ((entry.year_numeric ?? 0) > maamar.year.numeric && leftEvolutions.length < 6) {
        leftEvolutions.push(item);
      }
    }

    for (const km of graphDoc?.kushya_matrix ?? []) {
      if (bottomConcepts.length >= 6) break;
      if (km.occurrences.some((o) => o.maamar_id === maamar.maamar_id)) {
        const other = km.occurrences.find((o) => o.maamar_id !== maamar.maamar_id);
        const nodeId = `kushya:${km.kushya_id}`;
        bottomConcepts.push({
          id: nodeId,
          labelHe: km.label_he,
          ...(other !== undefined ? { subLabelHe: other.title_he } : {}),
          quadrant: "bottom",
          nodeKind: "Kushya",
          edgeKindName: "raises_kushya",
          edgeKind: "inferred",
          topicPageHref:
            buildTopicNodeUrl?.(nodeId, maamar.maamar_id) ??
            `/topics/node?id=${encodeURIComponent(nodeId)}&from=${encodeURIComponent(maamar.maamar_id)}`,
        });
      }
    }
  }

  const dedupeQuad = (items: readonly CompassNodeItem[]): readonly CompassNodeItem[] => {
    const byLabel = new Map<string, CompassNodeItem>();
    const richness = (it: CompassNodeItem): number =>
      (it.edgeKind === "verified" ? 4 : 0) +
      (it.externalUrl !== undefined && it.externalUrl !== "" ? 3 : 0) +
      (it.matchedCitationId !== undefined || it.matchedParallelId !== undefined ? 2 : 0) +
      (it.subLabelHe !== undefined && it.subLabelHe !== "" ? 2 : 0) +
      (it.fragmentHe !== undefined && it.fragmentHe !== "" ? 1 : 0);

    for (const item of items) {
      const key =
        item.nodeKind === "Maamar" && item.targetMaamarId !== undefined
          ? `maamar:${item.targetMaamarId}`
          : normMatchText(item.labelHe) || item.id;
      const prev = byLabel.get(key);
      if (prev === undefined || richness(item) > richness(prev)) {
        byLabel.set(key, item);
      }
    }
    return [...byLabel.values()].slice(0, 6);
  };

  const orderedTopRoots = [...topRoots].sort((a, b) => {
    const aHasSefaria = a.isUnavailable !== true && a.externalUrl?.startsWith("https://www.sefaria.org/") === true ? 1 : 0;
    const bHasSefaria = b.isUnavailable !== true && b.externalUrl?.startsWith("https://www.sefaria.org/") === true ? 1 : 0;
    return bHasSefaria - aHasSefaria;
  });

  return {
    topRoots: dedupeQuad(orderedTopRoots),
    rightPredecessors: dedupeQuad(rightPredecessors),
    leftEvolutions: dedupeQuad(leftEvolutions),
    bottomConcepts: dedupeQuad(bottomConcepts),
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
    let qualifiesCount = 0;
    let drushCount = 0;
    const angleGroups = entry.angles.map((ang, aIdx) => {
      const isDifficulty = /קושי|דקדוק|סתיר/.test(ang.angle_label_he);
      const isQualifies = /סייג|גדר|מצמצם|דווקא|דוקא|חילוק/.test(ang.angle_label_he);
      const isDrush = /דרוש|חסידות|פנימיות|עבודה/.test(ang.angle_label_he);
      if (isDifficulty) bridgeCount += ang.sm_occurrences.length;
      else if (isQualifies) qualifiesCount += ang.sm_occurrences.length;
      else if (isDrush) drushCount += ang.sm_occurrences.length;
      else expoundsCount += ang.sm_occurrences.length;
      return {
        angleId: ang.angle_id,
        angleLabelHe: ang.angle_label_he,
        occurrences: ang.sm_occurrences.map((occ) => ({
          maamarId: occ.maamar_id,
          segIndex: occ.seg_index,
          intentLabelHe: isDifficulty
            ? "מקשה ומתרץ"
            : isQualifies
              ? SCITE_INTENT_LABELS.qualifies_scope.labelHe
              : isDrush
                ? SCITE_INTENT_LABELS.reinterprets_baal_drush.labelHe
                : aIdx === 0
                  ? "דורש ומבאר"
                  : "זווית נוספת",
        })),
      };
    });
    const totalCitations = expoundsCount + bridgeCount + qualifiesCount + drushCount;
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
      ...(qualifiesCount > 0
        ? [
            {
              intentKey: "qualifies_scope",
              labelHe: SCITE_INTENT_LABELS.qualifies_scope.labelHe,
              labelEn: SCITE_INTENT_LABELS.qualifies_scope.labelEn,
              count: qualifiesCount,
            },
          ]
        : []),
      ...(drushCount > 0
        ? [
            {
              intentKey: "reinterprets_baal_drush",
              labelHe: SCITE_INTENT_LABELS.reinterprets_baal_drush.labelHe,
              labelEn: SCITE_INTENT_LABELS.reinterprets_baal_drush.labelEn,
              count: drushCount,
            },
          ]
        : []),
    ];
    items.push({
      sourceRef: entry.base_ref,
      displayHe: entry.display_he,
      ...(isLiturgyCitation({
        sefaria_ref: entry.base_ref,
        display_ref_he: entry.display_he,
      })
        ? { category: "liturgy" }
        : {}),
      totalCitations,
      tallies,
      angleGroups,
    });
  }
  return items;
}

export { formatGenealogyTierTag, GENEALOGY_TIER_LABELS_HE };

export function buildGenealogyRoots(
  graphDoc: GraphDocument | null,
  q: string,
): readonly GenealogyTreeNodeView[] {
  return buildLineageTriadGenealogyRoots(graphDoc, {
    query: q,
    matchFilter: (fields, query) => matchesQuery(fields, query, { domain: "topic" }),
    formatRef: formatRefUi,
  });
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
            nodeKind: node.kind,
            labelHe:
              (cleanMid !== undefined ? tocById[cleanMid]?.header_he : undefined) ??
              node.labelHe,
            kindLabelHe: node.kind,
            ...(step !== undefined ? { edgeKindName: step.edgeKind } : {}),
            ...(node.sefariaRef !== undefined ? { sefariaRef: node.sefariaRef } : {}),
            ...(node.court !== undefined ? { court: node.court } : {}),
            ...(node.year !== undefined ? { year: node.year } : {}),
            ...(node.tier !== undefined ? { tier: node.tier } : {}),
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
      readonly nodeKind?: "Maamar" | "Kushya" | "HalachaBridge" | "Mashal" | "CanonicalSource";
      readonly sefariaRef?: string;
      readonly maamarId?: string;
      readonly segIndex?: number | null;
    }
  >();

  const ensureNode = (
    id: string,
    meta: {
      readonly labelHe: string;
      readonly kindLabelHe: string;
      readonly nodeKind?: "Maamar" | "Kushya" | "HalachaBridge" | "Mashal" | "CanonicalSource";
      readonly sefariaRef?: string;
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
      kindLabelHe: `מאמר (${formatHebrewYearDisplay(te.year_he ?? "")})`,
      nodeKind: "Maamar",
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
    ensureNode(hid, {
      labelHe: km.label_he,
      kindLabelHe: "קושיא משותפת",
      nodeKind: "Kushya",
    });
    const c = idfCost(km.occurrences.length);
    for (const occ of km.occurrences) {
      const mid = `m:${occ.maamar_id}`;
      if (adj.has(mid)) addUndirected(mid, hid, c, "חולק קושיא");
    }
  }
  for (const hb of graphDoc.halacha_bridge_graph ?? []) {
    const hid = `hb:${hb.bridge_id}`;
    ensureNode(hid, {
      labelHe:
        hb.halacha_display_he ??
        hb.halacha_work_he ??
        hb.halacha_ref ??
        hb.bridge_id.replace(/_/g, " "),
      kindLabelHe: "גשר הלכה",
      nodeKind: "HalachaBridge",
    });
    const c = idfCost(hb.occurrences.length);
    for (const occ of hb.occurrences) {
      const mid = `m:${occ.maamar_id}`;
      if (adj.has(mid)) addUndirected(mid, hid, c, "גשר הלכה–חסידות");
    }
  }
  for (const ms of graphDoc.mashal_index ?? []) {
    const hid = `ms:${ms.mashal_id}`;
    ensureNode(hid, {
      labelHe: ms.title_he,
      kindLabelHe: "משל משותף",
      nodeKind: "Mashal",
    });
    const c = idfCost(ms.occurrences.length);
    for (const occ of ms.occurrences) {
      const mid = `m:${occ.maamar_id}`;
      if (adj.has(mid)) addUndirected(mid, hid, c, "משל משותף");
    }
  }
  for (const ex of graphDoc.citation_expounder_graph ?? []) {
    const hid = `ex:${ex.base_ref}`;
    const occs = ex.angles.flatMap((a) => a.sm_occurrences);
    ensureNode(hid, {
      labelHe: ex.display_he,
      kindLabelHe: "מקור משותף",
      nodeKind: "CanonicalSource",
      sefariaRef: ex.base_ref,
    });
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
            ...(meta.nodeKind !== undefined ? { nodeKind: meta.nodeKind } : {}),
            ...(meta.sefariaRef !== undefined ? { sefariaRef: meta.sefariaRef } : {}),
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

const HEBREW_WORD_CHAR_RE = new RegExp(`[${HEBREW_COMBINING_MARK_CLASS_SOURCE}\\u05D0-\\u05EA"'״׳]`);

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

/* --------------------------------------------------------------------------
   Phase 2 Adapter Helpers (Cross-Year Matrix/River & Apparatus 2.0)
   -------------------------------------------------------------------------- */

export function buildCrossYearSiblingsForMaamar(
  matrixDoc: unknown,
  maamarId: string,
  fallbackMaamarim?: readonly Maamar[],
): CrossYearSiblingsSummary {
  const compiled = getCompiledCrossYearMatrix(matrixDoc, fallbackMaamarim);
  return getCrossYearSiblingsForMaamar(compiled, maamarId);
}

export function buildCrossYearRiverBuckets(
  group: CrossYearGroup,
): readonly CrossYearEraBucket[] {
  return bucketGroupRowsByEra(group);
}

export function filterCrossYearMatrixGroups(
  matrixDoc: unknown,
  filters?: CrossYearFilterOptions,
  fallbackMaamarim?: readonly Maamar[],
): readonly CrossYearGroup[] {
  const compiled = getCompiledCrossYearMatrix(matrixDoc, fallbackMaamarim);
  return filterCrossYearGroups(compiled, filters);
}

export function buildExpoundersV2View(
  expounders: readonly Phase2ExpoundingSource[] | undefined,
): ExpoundersV2Grouped {
  return groupExpoundersV2(expounders);
}

export function buildDisputationComparePairs(inputs: {
  readonly maamar?: Phase2Maamar | null | undefined;
  readonly citation?: Phase2Citation | null | undefined;
  readonly parallels?: readonly Parallel[] | undefined;
}): readonly DisputationPair[] {
  return buildDisputationPairs(inputs);
}

export function buildMaamarCorrespondenceCards(
  maamar: Phase2Maamar,
): readonly CorrespondenceCardModel[] {
  return extractMaamarCorrespondences(maamar);
}

export function classifyCitationGirsaBadge(
  citation: Phase2Citation,
  options?: {
    readonly anchorIdx?: number | undefined;
    readonly pointedQuoteOverride?: string | undefined;
  },
): GirsaVariantClassification | null {
  return classifyCitationGirsaVariant(citation, options);
}

export function filterVisibleCitationsForLens<T extends Pick<Phase2Citation, "citation_mode">>(
  citations: readonly T[],
  lensLevel: ReadingLensLevel,
  includeImplicitAllusions = true,
): readonly T[] {
  return partitionCitationsByImplicitTier(citations, lensLevel, {
    includeImplicitAllusions,
  }).visibleCitations;
}

export {
  CANONICAL_SOURCE_CATEGORIES,
  diffGroupCitationAnchors,
  getSourceCategoryMeta,
  HISTORICAL_ERA_BANDS,
  isImplicitAllusionCitation,
  isLiturgyCitation,
  LITURGY_CATEGORY_META,
  resolveCitationChronologyTier,
  shouldDisplayCitationAtLens,
  sortSourceCategories,
  type CompiledCrossYearMatrix,
  type CorrespondenceCardModel,
  type CrossYearEraBucket,
  type CrossYearFilterOptions,
  type CrossYearGroup,
  type CrossYearSiblingsSummary,
  type DisputationPair,
  type ExpoundersV2Grouped,
  type GirsaVariantClassification,
  type SourceCategoryMeta,
};
