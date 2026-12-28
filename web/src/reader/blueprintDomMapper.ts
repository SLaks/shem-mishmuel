/**
 * TreeWalker Word-Index-to-DOM-Range Mapper & CSS Custom Highlight API Engine
 * for Intra-Paragraph Phrase-Level Argument Blueprints (`::highlight(bp-keystone)`
 * and `::highlight(bp-echo)`).
 *
 * Strictly zero-mutation on `<SegmentMakor>` React DOM nodes:
 *   - Walks `.makor-passage` text nodes while skipping non-source decorative badges
 *     (`.typo-inline-corr`, `.rt-inline-exp`, `.self-ref-inline-badge`, `.cit-sup`,
 *     `.cit-sup-group`) so whitespace word indices `[startWordIdx, endWordIdx)` map
 *     1-for-1 across vocalization, punctuation, RT, gloss, and citation toggles.
 *   - Verifies the 3-letter Hebrew consonantal checksum (`checksum_3cons`), snapping
 *     across +-2 adjacent words if modern punctuation edits split or joined a boundary.
 *   - Enforces Kinyan active-recall veil (`yesod` and `tirutz` spans stay unhighlighted
 *     until the reader reveals the segment).
 */

import type { BlueprintStageKind } from "../types/corpus.ts";

export interface BlueprintWordSpanSpec {
  readonly word_range: readonly [number, number];
  readonly checksum_3cons: string;
}

export interface BlueprintMoveSpec {
  readonly step_id: string;
  readonly seg_index: number;
  readonly move_index: number;
  readonly sub_label_he: string;
  readonly stage: BlueprintStageKind;
  readonly summary_he: string;
  readonly boundary_hash?: string;
  readonly hinge_span?: BlueprintWordSpanSpec;
  readonly phrase_span: BlueprintWordSpanSpec;
  readonly extent_span: BlueprintWordSpanSpec;
  readonly resolves_step_id?: string;
  readonly role_marginals?: Readonly<Record<string, number>>;
  readonly linked_parallel_ids?: readonly string[];
  readonly linked_citation_ids?: readonly string[];
  readonly linked_self_ref_ids?: readonly string[];
  readonly sugya_dossier_ids?: readonly string[];
}

export interface MappedDomWordToken {
  readonly wordIndex: number;
  readonly surface: string;
  readonly consonants: string;
  readonly startNode: Text;
  readonly startOffset: number;
  readonly endNode: Text;
  readonly endOffset: number;
}

export interface MarginZoneRailBar {
  readonly stepId: string;
  readonly subLabelHe: string;
  readonly stage: string;
  readonly summaryHe: string;
  readonly topPx: number;
  readonly heightPx: number;
  readonly isVeiled: boolean;
}

const SKIPPED_BADGE_SELECTOR =
  ".typo-inline-corr, .rt-inline-exp, .self-ref-inline-badge, .cit-sup, .cit-sup-group";

const HE_CONSONANT_ONLY_RE = /[^א-ת]+/g;
const HEBREW_PRESENTATION_FORMS_RE = /[\uFB1D-\uFB4F]/;

/** Extract only Hebrew base consonants (`א-ת`), stripping nikud, cantillation, and punctuation. */
export function extractHebrewConsonants(text: string): string {
  const normalized = HEBREW_PRESENTATION_FORMS_RE.test(text) ? text.normalize("NFKC") : text;
  return normalized.replace(HE_CONSONANT_ONLY_RE, "");
}

/** Compute the 3-letter Hebrew consonantal checksum matching Python `compute_3cons_checksum`. */
export function compute3ConsChecksum(words: readonly string[]): string {
  let acc = "";
  for (const w of words) {
    acc += extractHebrewConsonants(w);
    if (acc.length >= 3) return acc.slice(0, 3);
  }
  return acc;
}

/**
 * Pure whitespace word tokenizer + checksum resolver over a plain string (for unit tests
 * and snippet previews without a browser DOM).
 */
export function resolveWordSpanInText(
  text: string,
  spec: BlueprintWordSpanSpec,
): {
  readonly startWordIdx: number;
  readonly endWordIdx: number;
  readonly charStart: number;
  readonly charEnd: number;
  readonly textSlice: string;
  readonly checksumMatched: boolean;
} | null {
  const words: { readonly start: number; readonly end: number; readonly word: string }[] = [];
  const re = /\S+/g;
  let match: RegExpExecArray | null;
  while ((match = re.exec(text)) !== null) {
    words.push({
      start: match.index,
      end: match.index + match[0].length,
      word: match[0],
    });
  }
  if (words.length === 0) return null;

  const [rawStart, rawEnd] = spec.word_range;
  const spanLen = Math.max(1, rawEnd - rawStart);
  const candidates = [0, -1, 1, -2, 2];

  let chosenStart = Math.max(0, Math.min(words.length - 1, rawStart));
  let chosenEnd = Math.max(chosenStart + 1, Math.min(words.length, chosenStart + spanLen));
  let matched = false;

  for (const delta of candidates) {
    const probeStart = rawStart + delta;
    if (probeStart < 0 || probeStart >= words.length) continue;
    const probeEnd = Math.min(words.length, probeStart + spanLen);
    if (probeEnd <= probeStart) continue;
    const sliceWords = words.slice(probeStart, probeEnd).map((w) => w.word);
    if (spec.checksum_3cons === "" || compute3ConsChecksum(sliceWords) === spec.checksum_3cons) {
      chosenStart = probeStart;
      chosenEnd = probeEnd;
      matched = true;
      break;
    }
  }

  const firstTok = words[chosenStart];
  const lastTok = words[chosenEnd - 1];
  if (!firstTok || !lastTok) return null;
  return {
    startWordIdx: chosenStart,
    endWordIdx: chosenEnd,
    charStart: firstTok.start,
    charEnd: lastTok.end,
    textSlice: text.slice(firstTok.start, lastTok.end),
    checksumMatched: matched,
  };
}

function isInsideSkippedBadge(node: Node, stopRoot: Element): boolean {
  let cur: Node | null = node.parentNode;
  while (cur !== null && cur !== stopRoot) {
    if (cur instanceof Element && cur.matches(SKIPPED_BADGE_SELECTOR)) {
      return true;
    }
    cur = cur.parentNode;
  }
  return false;
}

/**
 * Walk all `<p class="makor-passage">` elements inside a segment container (`#seg-N`),
 * emitting ordered `MappedDomWordToken` entries whose indices align 1-for-1 with `source_raw`.
 */
export function collectSegmentDomWords(segmentContainer: Element): readonly MappedDomWordToken[] {
  const doc = segmentContainer.ownerDocument;
  const passages = segmentContainer.querySelectorAll(".makor-passage");
  const charStream: { readonly node: Text; readonly offset: number; readonly ch: string }[] = [];

  passages.forEach((passage, pIdx) => {
    if (pIdx > 0 && charStream.length > 0) {
      const last = charStream[charStream.length - 1];
      if (last && !/\s/.test(last.ch)) {
        charStream.push({ node: last.node, offset: last.offset + 1, ch: " " });
      }
    }
    const walker = doc.createTreeWalker(passage, NodeFilter.SHOW_TEXT);
    let current = walker.nextNode();
    while (current !== null) {
      if (current instanceof Text && !isInsideSkippedBadge(current, passage)) {
        const val = current.nodeValue ?? "";
        for (let i = 0; i < val.length; i++) {
          const ch = val[i];
          if (ch !== undefined) {
            charStream.push({ node: current, offset: i, ch });
          }
        }
      }
      current = walker.nextNode();
    }
  });

  const tokens: MappedDomWordToken[] = [];
  let idx = 0;
  while (idx < charStream.length) {
    while (idx < charStream.length && /\s/.test(charStream[idx]?.ch ?? " ")) {
      idx++;
    }
    if (idx >= charStream.length) break;
    const startItem = charStream[idx];
    let endIdx = idx;
    let surface = "";
    while (endIdx < charStream.length && !/\s/.test(charStream[endIdx]?.ch ?? " ")) {
      surface += charStream[endIdx]?.ch ?? "";
      endIdx++;
    }
    const lastItem = charStream[endIdx - 1];
    if (startItem && lastItem && surface !== "") {
      tokens.push({
        wordIndex: tokens.length,
        surface,
        consonants: extractHebrewConsonants(surface),
        startNode: startItem.node,
        startOffset: startItem.offset,
        endNode: lastItem.node,
        endOffset: lastItem.offset + 1,
      });
    }
    idx = endIdx;
  }
  return tokens;
}

/**
 * Map a `BlueprintWordSpanSpec` (`[startWordIdx, endWordIdx)` + `checksum_3cons`) onto
 * a live browser `Range` inside `segmentContainer`, tolerating +-2-word punctuation drift.
 */
export function mapWordSpanToDomRange(
  segmentContainer: Element,
  spec: BlueprintWordSpanSpec,
  cachedTokens?: readonly MappedDomWordToken[],
): Range | null {
  const tokens = cachedTokens ?? collectSegmentDomWords(segmentContainer);
  if (tokens.length === 0) return null;

  const [rawStart, rawEnd] = spec.word_range;
  const spanLen = Math.max(1, rawEnd - rawStart);
  let bestStart = Math.max(0, Math.min(tokens.length - 1, rawStart));
  let bestEnd = Math.max(bestStart + 1, Math.min(tokens.length, bestStart + spanLen));

  for (const delta of [0, -1, 1, -2, 2]) {
    const pStart = rawStart + delta;
    if (pStart < 0 || pStart >= tokens.length) continue;
    const pEnd = Math.min(tokens.length, pStart + spanLen);
    if (pEnd <= pStart) continue;
    const chk = tokens
      .slice(pStart, pEnd)
      .map((t) => t.consonants)
      .join("")
      .slice(0, 3);
    if (spec.checksum_3cons === "" || chk === spec.checksum_3cons) {
      bestStart = pStart;
      bestEnd = pEnd;
      break;
    }
  }

  const firstTok = tokens[bestStart];
  const lastTok = tokens[bestEnd - 1];
  if (!firstTok || !lastTok) return null;

  try {
    const range = segmentContainer.ownerDocument.createRange();
    range.setStart(firstTok.startNode, firstTok.startOffset);
    range.setEnd(lastTok.endNode, lastTok.endOffset);
    return range;
  } catch {
    return null;
  }
}

export function isMoveVeiledInKinyan(
  move: Pick<BlueprintMoveSpec, "stage" | "seg_index">,
  isKinyan: boolean,
  kinyanRevealed: ReadonlySet<string>,
): boolean {
  if (!isKinyan) return false;
  if (move.stage !== "yesod" && move.stage !== "tirutz") return false;
  return (
    !kinyanRevealed.has("mavo") &&
    !kinyanRevealed.has(`seg-${String(move.seg_index)}`)
  );
}

interface CssHighlightRegistryLike {
  set(name: string, highlight: unknown): void;
  delete(name: string): boolean;
}

type CssHighlightConstructorLike = new (...ranges: Range[]) => unknown;

function getCssHighlightApi(): {
  readonly registry: CssHighlightRegistryLike;
  readonly HighlightCtor: CssHighlightConstructorLike;
} | null {
  const g = globalThis as unknown as {
    readonly CSS?: { readonly highlights?: CssHighlightRegistryLike };
    readonly Highlight?: CssHighlightConstructorLike;
  };
  if (g.CSS?.highlights !== undefined && typeof g.Highlight === "function") {
    return { registry: g.CSS.highlights, HighlightCtor: g.Highlight };
  }
  return null;
}

/**
 * Sync `::highlight(bp-keystone)` and `::highlight(bp-echo)` via the browser CSS Custom
 * Highlight API (and set `data-bp-fallback-active` on `.segment-block` when unavailable).
 */
export function syncBlueprintCssHighlights(options: {
  readonly rootEl: ParentNode;
  readonly moves: readonly BlueprintMoveSpec[];
  readonly focusStepId: string | null;
  readonly spineSkimActive: boolean;
  readonly isKinyan: boolean;
  readonly kinyanRevealed: ReadonlySet<string>;
}): { readonly keystoneCount: number; readonly echoCount: number; readonly usedCustomHighlightApi: boolean } {
  const { rootEl, moves, focusStepId, spineSkimActive, isKinyan, kinyanRevealed } = options;
  const api = getCssHighlightApi();

  const focusMove = focusStepId !== null ? moves.find((m) => m.step_id === focusStepId) : undefined;
  const echoStepIds = new Set<string>();
  if (focusMove) {
    if (focusMove.resolves_step_id) {
      echoStepIds.add(focusMove.resolves_step_id);
    }
    for (const m of moves) {
      if (m.resolves_step_id === focusMove.step_id) {
        echoStepIds.add(m.step_id);
      }
    }
  }

  const keystoneRanges: Range[] = [];
  const echoRanges: Range[] = [];
  const tokenCache = new Map<number, readonly MappedDomWordToken[]>();

  const getSegElAndTokens = (
    segIndex: number,
  ): { readonly el: Element; readonly tokens: readonly MappedDomWordToken[] } | null => {
    const el = rootEl.querySelector(`#seg-${String(segIndex)}`);
    if (!el) return null;
    let toks = tokenCache.get(segIndex);
    if (!toks) {
      toks = collectSegmentDomWords(el);
      tokenCache.set(segIndex, toks);
    }
    return { el, tokens: toks };
  };

  for (const mv of moves) {
    if (isMoveVeiledInKinyan(mv, isKinyan, kinyanRevealed)) {
      continue;
    }
    const isFocused = focusStepId !== null && mv.step_id === focusStepId;
    const isEcho = echoStepIds.has(mv.step_id);
    const includeKeystone = isFocused || (spineSkimActive && focusStepId === null);
    if (!includeKeystone && !isEcho) continue;

    const segInfo = getSegElAndTokens(mv.seg_index);
    if (!segInfo) continue;
    const rng = mapWordSpanToDomRange(segInfo.el, mv.phrase_span, segInfo.tokens);
    if (!rng) continue;
    if (includeKeystone) {
      keystoneRanges.push(rng);
    } else if (isEcho) {
      echoRanges.push(rng);
    }
  }

  if (api !== null) {
    if (keystoneRanges.length > 0) {
      api.registry.set("bp-keystone", new api.HighlightCtor(...keystoneRanges));
    } else {
      api.registry.delete("bp-keystone");
    }
    if (echoRanges.length > 0) {
      api.registry.set("bp-echo", new api.HighlightCtor(...echoRanges));
    } else {
      api.registry.delete("bp-echo");
    }
    return {
      keystoneCount: keystoneRanges.length,
      echoCount: echoRanges.length,
      usedCustomHighlightApi: true,
    };
  }

  const activeFallbackSegs = new Set<number>();
  for (const mv of moves) {
    if (isMoveVeiledInKinyan(mv, isKinyan, kinyanRevealed)) continue;
    const isFocused = focusStepId !== null && mv.step_id === focusStepId;
    if (isFocused || (spineSkimActive && focusStepId === null)) {
      activeFallbackSegs.add(mv.seg_index);
    }
  }
  rootEl.querySelectorAll(".segment-block").forEach((segEl) => {
    const rawSeg = Number(segEl.getAttribute("data-seg") ?? "0");
    if (activeFallbackSegs.has(rawSeg)) {
      segEl.setAttribute("data-bp-fallback-active", "1");
    } else {
      segEl.removeAttribute("data-bp-fallback-active");
    }
  });

  return {
    keystoneCount: keystoneRanges.length,
    echoCount: echoRanges.length,
    usedCustomHighlightApi: false,
  };
}

/** Clear all blueprint CSS Custom Highlights (and fallback DOM attributes) on unmount or discourse switch. */
export function clearBlueprintCssHighlights(rootEl?: ParentNode): void {
  const api = getCssHighlightApi();
  if (api !== null) {
    api.registry.delete("bp-keystone");
    api.registry.delete("bp-echo");
  }
  if (rootEl !== undefined) {
    rootEl.querySelectorAll("[data-bp-fallback-active]").forEach((el) => {
      el.removeAttribute("data-bp-fallback-active");
    });
  }
}

/**
 * Measure vertical extent bars (`topPx`, `heightPx`) relative to `segmentContainer`
 * from `extent_span` `Range.getClientRects()` for the RTL right-margin zone rail.
 */
export function measureSegmentMarginRailBars(
  segmentContainer: HTMLElement,
  segMoves: readonly BlueprintMoveSpec[],
  isKinyan: boolean,
  kinyanRevealed: ReadonlySet<string>,
): readonly MarginZoneRailBar[] {
  if (segMoves.length === 0) return [];
  const containerRect = segmentContainer.getBoundingClientRect();
  if (containerRect.height <= 0) return [];
  const tokens = collectSegmentDomWords(segmentContainer);
  if (tokens.length === 0) return [];

  const bars: MarginZoneRailBar[] = [];
  for (const mv of segMoves) {
    const rng = mapWordSpanToDomRange(segmentContainer, mv.extent_span, tokens);
    if (!rng) continue;
    const rects = rng.getClientRects();
    let minTop = Number.POSITIVE_INFINITY;
    let maxBottom = Number.NEGATIVE_INFINITY;
    for (const r of rects) {
      if (r.height <= 0 && r.width <= 0) continue;
      if (r.top < minTop) minTop = r.top;
      if (r.bottom > maxBottom) maxBottom = r.bottom;
    }
    if (!Number.isFinite(minTop) || !Number.isFinite(maxBottom)) {
      const box = rng.getBoundingClientRect();
      minTop = box.top;
      maxBottom = box.bottom;
    }
    const topPx = Math.max(0, Math.round(minTop - containerRect.top));
    const heightPx = Math.max(18, Math.round(maxBottom - minTop));
    bars.push({
      stepId: mv.step_id,
      subLabelHe: mv.sub_label_he,
      stage: mv.stage,
      summaryHe: mv.summary_he,
      topPx,
      heightPx,
      isVeiled: isMoveVeiledInKinyan(mv, isKinyan, kinyanRevealed),
    });
  }
  return bars;
}

/**
 * Smooth-scroll a mapped phrase `Range` (or fallback segment element) to ~30% from the
 * top of the viewport so surrounding preceding & following lines stay visible.
 */
export function scrollBlueprintMoveIntoView(
  rootEl: ParentNode,
  move: BlueprintMoveSpec,
): boolean {
  const segEl = rootEl.querySelector(`#seg-${String(move.seg_index)}`);
  if (!segEl) return false;
  const rng = mapWordSpanToDomRange(segEl, move.phrase_span);
  const targetRect = rng?.getBoundingClientRect() ?? segEl.getBoundingClientRect();
  if (typeof window !== "undefined" && targetRect.height >= 0) {
    const targetTop = Math.max(
      0,
      targetRect.top + window.scrollY - Math.round(window.innerHeight * 0.3),
    );
    window.scrollTo({ top: targetTop, behavior: "smooth" });
    return true;
  }
  segEl.scrollIntoView({ behavior: "smooth", block: "center" });
  return true;
}
