/**
 * Pure, framework-free 5-layer interval-sweep builder for annotated Hebrew
 * Shem MiShmuel Makor passages (`typos`, `rashei_tevos`, `glosses_he`,
 * `citations`, `self_refs`, and `editorial.punct_edits`).
 *
 * Outputs a deterministic tree of typed nodes with stable keys so React can
 * render `<SegmentMakor>` declaratively without `innerHTML` and without
 * replacing stable DOM `Text` nodes during hover, bookmark, or drawer updates.
 */

import { formatRefUi } from "../../ui-helpers.ts";
import type {
  Citation,
  RasheiTevosSpan,
  Segment,
  SelfRef,
  TermGloss,
  TocEntry,
  TypoCorrectionSpan,
} from "../types/corpus.ts";

function isHebrewMarkCode(code: number): boolean {
  return (
    code >= 0x0591 &&
    code <= 0x05c7 &&
    code !== 0x05be &&
    code !== 0x05c0 &&
    code !== 0x05c3 &&
    code !== 0x05c6
  );
}

const RAW_TO_POINTED_CACHE = new WeakMap<
  Segment,
  { readonly pointed: string; readonly map: readonly number[] }
>();

function getCachedRawToPointedMap(segment: Segment, raw: string, pointed: string): readonly number[] {
  const cached = RAW_TO_POINTED_CACHE.get(segment);
  if (cached?.pointed === pointed) {
    return cached.map;
  }
  const map = buildRawToPointedMap(raw, pointed);
  RAW_TO_POINTED_CACHE.set(segment, { pointed, map });
  return map;
}

export interface NumberedCitation extends Citation {
  readonly _num: number;
}

export interface MakorTextNode {
  readonly kind: "text";
  readonly key: string;
  readonly text: string;
}

export interface MakorCitSupNode {
  readonly kind: "cit-sup";
  readonly key: string;
  readonly href: string;
  readonly citationId: string;
  readonly anchorIdx: number;
  readonly title: string;
  readonly num: number;
  readonly isImplicitAllusion?: boolean;
}

export interface MakorCitSupGroupNode {
  readonly kind: "cit-sup-group";
  readonly key: string;
  readonly items: readonly MakorCitSupNode[];
}

export interface MakorTypoNode {
  readonly kind: "typo";
  readonly key: string;
  readonly typoId: string;
  readonly tabIndex: number | undefined;
  readonly orig: string;
  readonly sugg: string;
  readonly note: string;
  readonly inlineCorr: string | null;
  readonly children: readonly MakorNode[];
}

export interface MakorRtNode {
  readonly kind: "rt";
  readonly key: string;
  readonly rtId: string;
  readonly tabIndex: number | undefined;
  readonly expanded: string;
  readonly hasTypo: boolean;
  readonly inlineExp: string | null;
  readonly children: readonly MakorNode[];
}

export interface MakorGlossNode {
  readonly kind: "gloss";
  readonly key: string;
  readonly glossId: string;
  readonly tabIndex: number | undefined;
  readonly phrase: string;
  readonly gloss: string;
  readonly hasRt: boolean;
  readonly hasTypo: boolean;
  readonly children: readonly MakorNode[];
}

export interface MakorCitPhraseNode {
  readonly kind: "cit-phrase";
  readonly key: string;
  readonly href: string;
  readonly citationId: string;
  readonly citationIds: string;
  readonly anchorIdx: number;
  readonly title: string;
  readonly isUnconfirmed: boolean;
  readonly isImplicitAllusion?: boolean;
  readonly children: readonly MakorNode[];
}

export interface MakorSelfRefNode {
  readonly kind: "self-ref";
  readonly key: string;
  readonly href: string;
  readonly selfRefId: string;
  readonly title: string;
  readonly showBadge: boolean;
  readonly children: readonly MakorNode[];
}

export interface MakorPivotNode {
  readonly kind: "pivot";
  readonly key: string;
  readonly children: readonly MakorNode[];
}

export type MakorNode =
  | MakorTextNode
  | MakorCitSupNode
  | MakorCitSupGroupNode
  | MakorTypoNode
  | MakorRtNode
  | MakorGlossNode
  | MakorCitPhraseNode
  | MakorSelfRefNode
  | MakorPivotNode;

export interface PivotCharRange {
  readonly start: number;
  readonly end: number;
}

export interface BuildMakorOptions {
  readonly segment: Segment;
  readonly citations: readonly NumberedCitation[];
  readonly selfRefs?: readonly SelfRef[];
  readonly showNikud: boolean;
  readonly showPunct: boolean;
  readonly pivotRanges?: readonly PivotCharRange[];
  readonly rangeStart?: number;
  readonly rangeEnd?: number;
  readonly buildCitHref?: (cit: NumberedCitation, anchorIdx: number) => string;
  readonly buildSelfRefHref?: (sr: SelfRef, segIndex: number) => string;
  readonly tocById?: Readonly<Record<string, TocEntry>>;
}

interface NormalizedCitAnchor {
  readonly cs: number;
  readonly ce: number;
  readonly cit: NumberedCitation;
  readonly anchorIdx: number;
}

interface NormalizedSelfRef {
  readonly cs: number;
  readonly ce: number;
  readonly sr: SelfRef;
}

interface IndexedRtSpan extends RasheiTevosSpan {
  readonly _rtId: string;
}

interface IndexedGlossSpan extends TermGloss {
  readonly _glossId: string;
  readonly gs: number;
  readonly ge: number;
}

interface IndexedTypoSpan extends TypoCorrectionSpan {
  readonly _typoId: string;
  readonly ts: number;
  readonly te: number;
}

/**
 * Align every character index in `raw` (`0..raw.length`) to its starting index
 * in `pointed` (`source_nikud`), preserving maqaf (`U+05BE`) as structural text.
 */
export function buildRawToPointedMap(raw: string, pointed: string): readonly number[] {
  const rawLen = raw.length;
  const pointedLen = pointed.length;
  const map = new Array<number>(rawLen + 1);
  if (raw === pointed) {
    for (let i = 0; i <= rawLen; i++) {
      map[i] = i;
    }
    return map;
  }
  let pIdx = 0;
  for (let rIdx = 0; rIdx < rawLen; rIdx++) {
    map[rIdx] = pIdx;
    if (isHebrewMarkCode(raw.charCodeAt(rIdx))) {
      continue;
    }
    while (pIdx < pointedLen && isHebrewMarkCode(pointed.charCodeAt(pIdx))) {
      pIdx++;
    }
    if (pIdx < pointedLen) pIdx++;
    while (pIdx < pointedLen && isHebrewMarkCode(pointed.charCodeAt(pIdx))) {
      pIdx++;
    }
  }
  map[rawLen] = pointedLen;
  return map;
}

function defaultCitHref(cit: NumberedCitation, anchorIdx: number): string {
  const numStr = encodeURIComponent(String(cit._num));
  return `?footnote=${numStr}${anchorIdx > 0 ? `&anchor=${String(anchorIdx)}` : ""}`;
}

function defaultSelfRefHref(sr: SelfRef): string {
  return `?selfref=${encodeURIComponent(sr.self_ref_id)}`;
}

/**
 * Build a deterministic, ordered array of typed `MakorNode` elements for a
 * segment (or sub-segment range `[rangeStart, rangeEnd)`).
 */
export function buildAnnotatedMakorNodes(options: BuildMakorOptions): readonly MakorNode[] {
  const {
    segment,
    citations,
    selfRefs = [],
    showNikud,
    showPunct,
    pivotRanges = [],
    buildCitHref = defaultCitHref,
    buildSelfRefHref = defaultSelfRefHref,
    tocById = {},
  } = options;

  const raw = segment.source_raw;
  const pointed = showNikud && segment.source_nikud ? segment.source_nikud : raw;
  const rStart = Math.max(0, Math.min(raw.length, options.rangeStart ?? 0));
  const rEnd = Math.max(rStart, Math.min(raw.length, options.rangeEnd ?? raw.length));

  const rawToPointedStart = getCachedRawToPointedMap(segment, raw, pointed);

  const citEndMap = new Map<number, { cit: NumberedCitation; anchorIdx: number }[]>();
  const normCits: NormalizedCitAnchor[] = [];
  for (const c of citations) {
    const anchorsList = [c.source_anchor, ...(c.extra_anchors ?? [])];
    for (let aIdx = 0; aIdx < anchorsList.length; aIdx++) {
      const anc = anchorsList[aIdx];
      if (!anc) continue;
      const cs = Math.max(rStart, Math.min(rEnd, anc.char_start));
      const ce = Math.max(cs, Math.min(rEnd, anc.char_end));
      if (ce <= cs) continue;
      // Two-tier UI contract: `remez` citations omit inline phrase underline clutter while keeping footnote sup & Remez drawer
      if (c.apparatus_tier !== "remez") {
        normCits.push({ cs, ce, cit: c, anchorIdx: aIdx });
      }
      let list = citEndMap.get(ce);
      if (!list) {
        list = [];
        citEndMap.set(ce, list);
      }
      list.push({ cit: c, anchorIdx: aIdx });
    }
  }
  normCits.sort((a, b) => a.cs - b.cs);

  const normSelfRefs: NormalizedSelfRef[] = [];
  for (const sr of selfRefs) {
    const anc = sr.source_anchor;
    if (!anc) continue;
    const cs = Math.max(rStart, Math.min(rEnd, anc.char_start));
    const ce = Math.max(cs, Math.min(rEnd, anc.char_end));
    if (ce <= cs) continue;
    normSelfRefs.push({ cs, ce, sr });
  }
  normSelfRefs.sort((a, b) => a.cs - b.cs);

  const segNum = String(segment.seg_index);
  const rawRtSpans: IndexedRtSpan[] = (segment.rashei_tevos ?? [])
    .map((rt, idx) => ({ ...rt, _rtId: `s${segNum}-rt${String(idx)}` }))
    .filter((rt) => rt.char_start >= rStart && rt.char_end > rt.char_start && rt.char_end <= rEnd)
    .sort((a, b) => a.char_start - b.char_start);
  const rtSpans: IndexedRtSpan[] = [];
  let lastRtEnd = rStart;
  for (const rt of rawRtSpans) {
    if (rt.char_start >= lastRtEnd) {
      rtSpans.push(rt);
      lastRtEnd = rt.char_end;
    }
  }

  const rawGlossSpans: IndexedGlossSpan[] = (segment.glosses_he ?? [])
    .map((g, idx) => ({
      ...g,
      _glossId: `s${segNum}-g${String(idx)}`,
      gs: Math.max(rStart, Math.min(rEnd, g.char_start)),
      ge: Math.max(rStart, Math.min(rEnd, g.char_end)),
    }))
    .filter((g) => g.ge > g.gs)
    .sort((a, b) => a.gs - b.gs);
  const glossSpans: IndexedGlossSpan[] = [];
  let lastGlossEnd = rStart;
  for (const g of rawGlossSpans) {
    if (g.gs >= lastGlossEnd) {
      glossSpans.push(g);
      lastGlossEnd = g.ge;
    }
  }

  const rawTypoSpans: IndexedTypoSpan[] = (segment.typos ?? [])
    .map((tp, idx) => ({
      ...tp,
      _typoId: `s${segNum}-tp${String(idx)}`,
      ts: Math.max(rStart, Math.min(rEnd, tp.char_start)),
      te: Math.max(rStart, Math.min(rEnd, tp.char_end)),
    }))
    .filter((tp) => tp.te > tp.ts)
    .sort((a, b) => a.ts - b.ts);
  const typoSpans: IndexedTypoSpan[] = [];
  let lastTypoEnd = rStart;
  for (const tp of rawTypoSpans) {
    if (tp.ts >= lastTypoEnd) {
      typoSpans.push(tp);
      lastTypoEnd = tp.te;
    }
  }

  const replaceAtStart = new Map<number, { readonly end: number; readonly text: string }>();
  const closeInsertsMap = new Map<number, string[]>();
  const afterSupInsertsMap = new Map<number, string[]>();
  const activePunct = showPunct ? (segment.editorial?.punct_edits ?? []) : [];
  for (const ed of activePunct) {
    const pos = ed.raw_pos;
    const repLen = ed.replace_len;
    if (pos < rStart || pos + repLen > rEnd) continue;
    if (repLen > 0) {
      replaceAtStart.set(pos, { end: pos + repLen, text: ed.text });
    } else {
      const txt = ed.text || "";
      // Classify opening (”/’) vs closing (“/‘/׳) quotes strictly by glyph identity
      // rather than prevChar whitespace heuristics so opening quotes after letters
      // or punctuation are never misrouted into closeInsertsMap.
      const isClosingQuote = /^[“‘׳]+$/.test(txt);
      // Half-open sub-segment boundary ownership `[rStart, rEnd)`:
      //   - A closing quote (`“`) at `pos === rStart` (when `rStart > 0`) belongs to the
      //     preceding sub-segment ending at `rStart`, never duplicated at the start of `[rStart, rEnd)`.
      //   - A trailing non-closing/opening insert (`”`) at `pos === rEnd` (when `rEnd < raw.length`)
      //     belongs to the following sub-segment starting at `rEnd`, never duplicated at the end of `[rStart, rEnd)`.
      if (isClosingQuote && rStart > 0 && pos === rStart) continue;
      if (!isClosingQuote && rEnd < raw.length && pos === rEnd) continue;
      const targetMap = isClosingQuote ? closeInsertsMap : afterSupInsertsMap;
      let list = targetMap.get(pos);
      if (!list) {
        list = [];
        targetMap.set(pos, list);
      }
      list.push(txt);
    }
  }

  const boundSet = new Set<number>([rStart, rEnd]);
  for (const nc of normCits) {
    boundSet.add(nc.cs);
    boundSet.add(nc.ce);
  }
  for (const pos of citEndMap.keys()) boundSet.add(pos);
  for (const nsr of normSelfRefs) {
    boundSet.add(nsr.cs);
    boundSet.add(nsr.ce);
  }
  for (const rt of rtSpans) {
    boundSet.add(rt.char_start);
    boundSet.add(rt.char_end);
  }
  for (const g of glossSpans) {
    boundSet.add(g.gs);
    boundSet.add(g.ge);
  }
  for (const tp of typoSpans) {
    boundSet.add(tp.ts);
    boundSet.add(tp.te);
  }
  const activePivots: PivotCharRange[] = [];
  if (pivotRanges.length > 0) {
    const sortedPivots = pivotRanges
      .map((pr) => ({
        start: Math.max(rStart, Math.min(rEnd, pr.start)),
        end: Math.max(rStart, Math.min(rEnd, pr.end)),
      }))
      .filter((pr) => pr.end > pr.start)
      .sort((a, b) => a.start - b.start);
    let lastPivotEnd = rStart;
    for (const pr of sortedPivots) {
      if (pr.start >= lastPivotEnd) {
        activePivots.push(pr);
        boundSet.add(pr.start);
        boundSet.add(pr.end);
        lastPivotEnd = pr.end;
      }
    }
  }
  for (const [rp, obj] of replaceAtStart.entries()) {
    boundSet.add(rp);
    boundSet.add(obj.end);
  }
  for (const pos of closeInsertsMap.keys()) boundSet.add(pos);
  for (const pos of afterSupInsertsMap.keys()) boundSet.add(pos);
  const bounds = [...boundSet].sort((a, b) => a - b);

  const nodes: MakorNode[] = [];

  const emitCloseInsertsAt = (pos: number): void => {
    const arr = closeInsertsMap.get(pos);
    if (arr !== undefined && arr.length > 0) {
      nodes.push({ kind: "text", key: `ci:${String(pos)}`, text: arr.join("") });
    }
  };

  const emitAfterSupInsertsAt = (pos: number): void => {
    const arr = afterSupInsertsMap.get(pos);
    if (arr !== undefined && arr.length > 0) {
      nodes.push({ kind: "text", key: `ai:${String(pos)}`, text: arr.join("") });
    }
  };

  const emitSupAt = (pos: number): void => {
    const rawList = citEndMap.get(pos);
    if (rawList === undefined || rawList.length === 0) return;
    const seenCids = new Set<string>();
    const supItems: MakorCitSupNode[] = [];
    for (const entry of rawList) {
      if (seenCids.has(entry.cit.citation_id)) continue;
      seenCids.add(entry.cit.citation_id);
      const c = entry.cit;
      const aIdx = entry.anchorIdx;
      supItems.push({
        kind: "cit-sup",
        key: `sup:${String(pos)}:${c.citation_id}:${String(aIdx)}`,
        href: buildCitHref(c, aIdx),
        citationId: c.citation_id,
        anchorIdx: aIdx,
        title: formatRefUi(c.sefaria_ref, c.display_ref_he),
        num: c._num,
        ...(c.citation_mode === "implicit_allusion" || c.apparatus_tier === "remez"
          ? { isImplicitAllusion: true }
          : {}),
      });
    }
    if (supItems.length > 1) {
      nodes.push({
        kind: "cit-sup-group",
        key: `supg:${String(pos)}`,
        items: supItems,
      });
    } else if (supItems[0]) {
      nodes.push(supItems[0]);
    }
  };

  emitCloseInsertsAt(rStart);
  emitSupAt(rStart);
  emitAfterSupInsertsAt(rStart);

  const seenTypoTab = new Set<string>();
  const seenRtTab = new Set<string>();
  const seenGlossTab = new Set<string>();

  let citCursor = 0;
  let srCursor = 0;
  let tpIdx = 0;
  let rtIdx = 0;
  let glossIdx = 0;
  let pivotIdx = 0;

  for (let k = 0; k < bounds.length - 1; k++) {
    const bStart = bounds[k];
    const bEnd = bounds[k + 1];
    if (bStart === undefined || bEnd === undefined || bEnd <= bStart) continue;

    const rep = replaceAtStart.get(bStart);
    let sliceText: string;
    if (rep?.end === bEnd) {
      sliceText = rep.text;
    } else {
      const pS = rawToPointedStart[bStart] ?? 0;
      const pE = rawToPointedStart[bEnd] ?? pointed.length;
      sliceText = pointed.slice(pS, pE);
    }

    const sliceKey = `${String(bStart)}-${String(bEnd)}`;
    let current: MakorNode = {
      kind: "text",
      key: `txt:${sliceKey}`,
      text: sliceText,
    };

    while (pivotIdx < activePivots.length) {
      const pvItem = activePivots[pivotIdx];
      if (pvItem === undefined || pvItem.end > bStart) break;
      pivotIdx++;
    }
    const candPv = activePivots[pivotIdx];
    if (candPv !== undefined && candPv.start <= bStart && bEnd <= candPv.end && !rep) {
      current = {
        kind: "pivot",
        key: `pv:${sliceKey}`,
        children: [current],
      };
    }

    while (citCursor < normCits.length) {
      const c = normCits[citCursor];
      if (c === undefined || c.ce > bStart) break;
      citCursor++;
    }
    const activeCits: NormalizedCitAnchor[] = [];
    for (let j = citCursor; j < normCits.length; j++) {
      const nc = normCits[j];
      if (nc === undefined || nc.cs > bStart) break;
      if (bEnd <= nc.ce) activeCits.push(nc);
    }

    while (srCursor < normSelfRefs.length) {
      const s = normSelfRefs[srCursor];
      if (s === undefined || s.ce > bStart) break;
      srCursor++;
    }
    let activeSr: NormalizedSelfRef | undefined;
    for (let j = srCursor; j < normSelfRefs.length; j++) {
      const nsr = normSelfRefs[j];
      if (nsr === undefined || nsr.cs > bStart) break;
      if (bEnd <= nsr.ce) {
        activeSr = nsr;
        break;
      }
    }
    const inSelfRef = activeCits.length === 0 && Boolean(activeSr);

    while (tpIdx < typoSpans.length) {
      const tItem = typoSpans[tpIdx];
      if (tItem === undefined || tItem.te > bStart) break;
      tpIdx++;
    }
    const candTp = typoSpans[tpIdx];
    const tp = candTp !== undefined && candTp.ts <= bStart && bEnd <= candTp.te ? candTp : undefined;
    let addTypoTab = false;
    if (tp) {
      addTypoTab = !inSelfRef && !seenTypoTab.has(tp._typoId);
      if (addTypoTab) seenTypoTab.add(tp._typoId);
      const displaySugg = showNikud && tp.suggested_nikud ? tp.suggested_nikud : tp.suggested_he;
      current = {
        kind: "typo",
        key: `tp:${sliceKey}:${tp._typoId}`,
        typoId: tp._typoId,
        tabIndex: addTypoTab ? 0 : undefined,
        orig: tp.original_he,
        sugg: displaySugg,
        note: tp.note_he || "",
        inlineCorr: bEnd === tp.te ? `[צ״ל ${displaySugg}]` : null,
        children: [current],
      };
    }

    while (rtIdx < rtSpans.length) {
      const rItem = rtSpans[rtIdx];
      if (rItem === undefined || rItem.char_end > bStart) break;
      rtIdx++;
    }
    const candRt = rtSpans[rtIdx];
    const rt = candRt !== undefined && candRt.char_start <= bStart && bEnd <= candRt.char_end ? candRt : undefined;
    let addRtTab = false;
    if (rt) {
      addRtTab =
        !inSelfRef &&
        !seenRtTab.has(rt._rtId) &&
        (!tp || (!addTypoTab && rt.char_end <= tp.te));
      if (addTypoTab || addRtTab) seenRtTab.add(rt._rtId);
      current = {
        kind: "rt",
        key: `rt:${sliceKey}:${rt._rtId}`,
        rtId: rt._rtId,
        tabIndex: addRtTab ? 0 : undefined,
        expanded: rt.expanded_he,
        hasTypo: Boolean(tp),
        inlineExp: bEnd === rt.char_end && rt.expanded_he ? `[${rt.expanded_he}]` : null,
        children: [current],
      };
    }

    while (glossIdx < glossSpans.length) {
      const gItem = glossSpans[glossIdx];
      if (gItem === undefined || gItem.ge > bStart) break;
      glossIdx++;
    }
    const candGloss = glossSpans[glossIdx];
    const gloss = candGloss !== undefined && candGloss.gs <= bStart && bEnd <= candGloss.ge ? candGloss : undefined;
    if (gloss) {
      const addGlossTab =
        !inSelfRef &&
        !seenGlossTab.has(gloss._glossId) &&
        (!tp || (!addTypoTab && gloss.ge <= tp.te)) &&
        (!rt || (!addRtTab && gloss.ge <= rt.char_end));
      if (addTypoTab || addRtTab || addGlossTab) seenGlossTab.add(gloss._glossId);
      current = {
        kind: "gloss",
        key: `gl:${sliceKey}:${gloss._glossId}`,
        glossId: gloss._glossId,
        tabIndex: addGlossTab ? 0 : undefined,
        phrase: gloss.phrase_he,
        gloss: gloss.gloss_he,
        hasRt: Boolean(rt),
        hasTypo: Boolean(tp),
        children: [current],
      };
    }

    if (activeCits.length > 0) {
      const sortedCits = activeCits.slice().sort((a, b) => {
        const lenDiff = a.ce - a.cs - (b.ce - b.cs);
        return lenDiff !== 0 ? lenDiff : a.cit._num - b.cit._num;
      });
      const primaryPair = sortedCits[0];
      if (primaryPair) {
        const primaryCit = primaryPair.cit;
        const primaryAnchorIdx = primaryPair.anchorIdx;
        const allIds = activeCits.map((nc) => nc.cit.citation_id).join(" ");
        const tipText = activeCits
          .map((nc) => `${String(nc.cit._num)}. ${formatRefUi(nc.cit.sefaria_ref, nc.cit.display_ref_he)}`)
          .join(" · ");
        current = {
          kind: "cit-phrase",
          key: `cp:${sliceKey}:${primaryCit.citation_id}`,
          href: buildCitHref(primaryCit, primaryAnchorIdx),
          citationId: primaryCit.citation_id,
          citationIds: allIds,
          anchorIdx: primaryAnchorIdx,
          title: tipText,
          isUnconfirmed: primaryCit.verification?.status === "unconfirmed_marked_circle",
          ...(primaryCit.citation_mode === "implicit_allusion"
            ? { isImplicitAllusion: true }
            : {}),
          children: [current],
        };
      }
    } else if (activeSr) {
      const sr = activeSr.sr;
      const targetToc = sr.target_maamar_id ? tocById[sr.target_maamar_id] : undefined;
      const dispRef = sr.display_ref_he ?? "";
      const srTip = targetToc ? `${targetToc.header_he} (${dispRef})` : dispRef;
      current = {
        kind: "self-ref",
        key: `sr:${sliceKey}:${sr.self_ref_id}`,
        href: buildSelfRefHref(sr, segment.seg_index),
        selfRefId: sr.self_ref_id,
        title: srTip,
        showBadge: bEnd === activeSr.ce,
        children: [current],
      };
    }

    nodes.push(current);
    emitCloseInsertsAt(bEnd);
    emitSupAt(bEnd);
    emitAfterSupInsertsAt(bEnd);
  }

  return nodes;
}
