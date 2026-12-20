/**
 * Corpus Self-Concordance & Live Frontend Sefaria Words/Topics API Fallback.
 *
 * Features:
 *   1. Proclitic-stripping Hebrew/Aramaic word lookup candidate generator
 *      (`וב...`, `מה...`, `לכ...`, absorbed definite `ה`, Piotrkow contractions,
 *      Aramaic emphatic `-א`, and morphological core stems).
 *   2. Offline *Shem MiShmuel* corpus self-concordance matcher across
 *      `concordance_terms.json`, loaded `Maamar` shards, and `TopicsDocument`.
 *   3. Live frontend client for Sefaria Words/Lexicon API (`api/words/<word>?lookup_ref=...`)
 *      and Topics API (`api/topics/<slug>`) with bounded in-memory LRU cache,
 *      `AbortSignal` cancellation, strict zero-DOM HTML/XSS sanitization,
 *      `https://www.sefaria.org/...` URL validation, and graceful offline degradation.
 */

import type { Maamar, TopicItem, TopicsDocument } from "../types/corpus.ts";
import { buildRawToPointedMap } from "../reader/makorSegments.ts";
import {
  coreHebrewStem,
  countHebrewLetters,
  decomposeHebrewProclitics,
  expandRabbinicToken,
  foldFinalHebrewLetters,
  hebrewConsonantSkeleton,
  normalizeHebrewQuotes,
  stripHebrewDiacritics,
} from "./diyukDiff.ts";

/* --------------------------------------------------------------------------
   1. Proclitic-Stripping Hebrew Word Lookup Candidate Generator
   -------------------------------------------------------------------------- */

export type HebrewLookupCandidateKind =
  | "surface_pointed"
  | "surface_unpointed"
  | "expanded_contraction"
  | "proclitic_stripped"
  | "definite_he_restored"
  | "aramaic_hebrew_norm"
  | "core_stem";

export interface HebrewLookupCandidate {
  /** Candidate lookup form suitable for Sefaria `api/words/<encoded>` or concordance index. */
  readonly form: string;
  /** Unpointed consonantal form (quotes normalized, maqaf stripped). */
  readonly unpointed: string;
  /** Proclitic prefix stripped to reach this candidate (`""` if none). */
  readonly strippedPrefix: string;
  readonly kind: HebrewLookupCandidateKind;
}

const OUTER_NON_WORD_RE =
  /^[^\u0591-\u05C7\u05D0-\u05EA]+|[^\u0591-\u05C7\u05D0-\u05EA'"׳״]+$/g;
const COMBINING_NIKUD_DETECT_RE = /[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4\u05C5\u05C7]/;

/**
 * Generate an ordered, deduplicated list of Hebrew/Aramaic lexicon and concordance
 * lookup candidates from a clicked surface word.
 */
export function generateHebrewLookupCandidates(rawWord: string): readonly HebrewLookupCandidate[] {
  if (!rawWord) return [];

  // If a maqaf-joined cluster was clicked, focus on the primary content token (longest Hebrew token)
  const parts = rawWord
    .split(/[\s\u05BE\u05C0\u05C3\u2013\u2014]+/)
    .map((p) => p.replace(OUTER_NON_WORD_RE, "").trim())
    .filter((p) => countHebrewLetters(p) >= 2);

  const primary =
    parts.length === 0
      ? rawWord.replace(OUTER_NON_WORD_RE, "").trim()
      : parts.reduce((best, cur) => (countHebrewLetters(cur) > countHebrewLetters(best) ? cur : best), parts[0] ?? "");

  if (countHebrewLetters(primary) < 2) return [];

  const seenForms = new Set<string>();
  const out: HebrewLookupCandidate[] = [];

  const pushCandidate = (
    form: string,
    unpointed: string,
    strippedPrefix: string,
    kind: HebrewLookupCandidateKind,
  ): void => {
    const cleanForm = form.trim();
    if (!cleanForm || countHebrewLetters(cleanForm) < 2) return;
    if (seenForms.has(cleanForm)) return;
    seenForms.add(cleanForm);
    out.push({ form: cleanForm, unpointed, strippedPrefix, kind });
  };

  const unpointedRaw = normalizeHebrewQuotes(stripHebrewDiacritics(primary));
  const hasNikud = COMBINING_NIKUD_DETECT_RE.test(primary);

  // 1. Unpointed surface form first (broadest headword match in Sefaria Words API)
  const pureConsSurface = unpointedRaw.replace(/[^\u05D0-\u05EA"']/g, "");
  pushCandidate(pureConsSurface, pureConsSurface, "", "surface_unpointed");

  // 2. Pointed surface form if distinct
  if (hasNikud) {
    pushCandidate(primary, pureConsSurface, "", "surface_pointed");
  }

  // 3. Expanded Piotrkow contraction / Divine-Name token (e.g. בחי' -> בחינת, הי' -> היה)
  const expanded = expandRabbinicToken(pureConsSurface).replace(/[^\u05D0-\u05EA]/g, "");
  if (expanded && expanded !== pureConsSurface) {
    pushCandidate(expanded, expanded, "", "expanded_contraction");
  }

  // 4. All valid 1-, 2-, and 3-letter proclitic decompositions (`וב...`, `מה...`, `לכ...`, `לכש...`)
  const baseForProclitics = expanded || pureConsSurface.replace(/[^\u05D0-\u05EA]/g, "");
  const decomps = decomposeHebrewProclitics(baseForProclitics, 2);
  const definiteRestoredQueue: ProcliticDecompositionItem[] = [];

  interface ProcliticDecompositionItem {
    readonly stem: string;
    readonly prefix: string;
  }

  for (const d of decomps) {
    if (d.prefix === "") continue;
    if (d.definiteHeRestored) {
      definiteRestoredQueue.push({ stem: d.stem, prefix: d.prefix });
    } else {
      pushCandidate(d.stem, d.stem, d.prefix, "proclitic_stripped");
    }
  }
  for (const d of definiteRestoredQueue) {
    pushCandidate(d.stem, d.stem, d.prefix, "definite_he_restored");
  }

  // 5. Aramaic emphatic `-א` -> bare stem & Hebrew `-ה` equivalent (e.g. דאורייתא -> אורייתא/אורייתה, נשמתא -> נשמה)
  for (const d of decomps) {
    if (d.definiteHeRestored) continue;
    const st = d.stem;
    if (st.length >= 4 && st.endsWith("א")) {
      const withoutAlef = st.slice(0, -1);
      pushCandidate(withoutAlef, withoutAlef, d.prefix, "aramaic_hebrew_norm");
      const withHe = `${withoutAlef}ה`;
      pushCandidate(withHe, withHe, d.prefix, "aramaic_hebrew_norm");
      if (st.endsWith("תא")) {
        const femHe = `${st.slice(0, -2)}ה`;
        pushCandidate(femHe, femHe, d.prefix, "aramaic_hebrew_norm");
      }
    }
  }

  // 6. Morphological core stem (stripping plural `-ים`/`-ות`/`-ין` & pronominal suffixes)
  const core = coreHebrewStem(baseForProclitics);
  if (core.length >= 3) {
    pushCandidate(core, core, "", "core_stem");
  }

  return out;
}

/* --------------------------------------------------------------------------
   2. Offline Corpus Self-Concordance Matcher
   -------------------------------------------------------------------------- */

export interface ConcordanceIndexOccurrenceInput {
  readonly maamar_id?: string | undefined;
  readonly maamar_idx?: number | undefined;
  readonly seg_index: number;
  readonly surface_he?: string | undefined;
  readonly snippet_he?: string | undefined;
  readonly step_he?: string | undefined;
  readonly year_he?: string | undefined;
  readonly section_title_he?: string | undefined;
  readonly header_he?: string | undefined;
}

export interface ConcordanceTermEntryInput {
  readonly stem?: string | undefined;
  readonly term_he?: string | undefined;
  readonly df?: number | undefined;
  readonly count?: number | undefined;
  readonly occurrences: readonly (
    | ConcordanceIndexOccurrenceInput
    | readonly [number | string, number]
    | readonly [number | string, number, string]
  )[];
}

/**
 * Flexible schema interface for `data/indexes/concordance_terms.json`
 * supporting both dictionary-keyed and array-structured index artifacts.
 */
export interface ConcordanceTermsDocumentLike {
  readonly schema_version?: string | undefined;
  readonly maamar_ids?: readonly string[] | undefined;
  readonly terms?:
    | Readonly<Record<string, ConcordanceTermEntryInput | readonly ConcordanceIndexOccurrenceInput[]>>
    | readonly ConcordanceTermEntryInput[]
    | undefined;
  readonly entries?: readonly ConcordanceTermEntryInput[] | undefined;
}

export interface CorpusConcordanceHit {
  readonly maamarId: string;
  readonly segIndex: number;
  readonly matchedStem: string;
  readonly matchedSurface: string;
  readonly before: string;
  readonly match: string;
  readonly after: string;
  readonly stepHe: string;
  readonly isCurrentMaamar: boolean;
  readonly source: "current_maamar" | "cached_shard" | "concordance_index";
}

export interface CorpusConcordanceResult {
  readonly queryWord: string;
  readonly candidates: readonly HebrewLookupCandidate[];
  readonly topicMatches: readonly TopicItem[];
  readonly hits: readonly CorpusConcordanceHit[];
  readonly totalIndexFrequency: number;
}

export interface SearchCorpusConcordanceOptions {
  readonly currentMaamar?: Maamar | null | undefined;
  readonly cachedMaamarim?: readonly Maamar[] | undefined;
  readonly concordanceIndex?: ConcordanceTermsDocumentLike | null | undefined;
  readonly topicsDoc?: TopicsDocument | null | undefined;
  readonly showNikud?: boolean | undefined;
  readonly maxHits?: number | undefined;
  readonly snippetRadius?: number | undefined;
}

function extractConcordanceSnippetFromSegment(
  maamar: Maamar,
  segIndex: number,
  candidateStems: ReadonlySet<string>,
  candidateSkeletons: ReadonlySet<string>,
  showNikud: boolean,
  radius: number,
): {
  readonly surface: string;
  readonly before: string;
  readonly match: string;
  readonly after: string;
  readonly stepHe: string;
} | null {
  const seg = maamar.segments.find((s) => s.seg_index === segIndex);
  if (seg === undefined || seg.discourse_role === "year_header" || !seg.source_raw) {
    return null;
  }

  const raw = seg.source_raw;
  const wordRegex = /[\u0591-\u05BD\u05BF-\u05C7\u05D0-\u05EA'"׳״]+/g;
  let matchStart = -1;
  let matchEnd = -1;

  let m: RegExpExecArray | null;
  while ((m = wordRegex.exec(raw)) !== null) {
    const tok = m[0];
    if (countHebrewLetters(tok) < 2) continue;
    const tokCands = generateHebrewLookupCandidates(tok);
    const hits = tokCands.some((tc) => {
      const folded = foldFinalHebrewLetters(tc.unpointed);
      return (
        candidateStems.has(tc.unpointed) ||
        candidateStems.has(folded) ||
        (folded.length >= 3 && candidateSkeletons.has(hebrewConsonantSkeleton(folded)))
      );
    });
    if (hits) {
      matchStart = m.index;
      matchEnd = m.index + tok.length;
      break;
    }
  }

  if (matchStart < 0 || matchEnd <= matchStart) return null;

  const display = showNikud && seg.source_nikud ? seg.source_nikud : raw;
  const rawToPointed = buildRawToPointedMap(raw, display);

  let winStart = Math.max(0, matchStart - radius);
  while (winStart > 0 && winStart < matchStart && !/\s/.test(raw[winStart - 1] ?? "")) {
    winStart--;
  }
  let winEnd = Math.min(raw.length, matchEnd + radius);
  while (winEnd < raw.length && winEnd > matchEnd && !/\s/.test(raw[winEnd] ?? "")) {
    winEnd++;
  }

  const pWinStart = rawToPointed[winStart] ?? 0;
  const pMatchStart = rawToPointed[matchStart] ?? pWinStart;
  const pMatchEnd = rawToPointed[matchEnd] ?? pMatchStart;
  const pWinEnd = rawToPointed[winEnd] ?? display.length;

  return {
    surface: display.slice(pMatchStart, pMatchEnd),
    before: (winStart > 0 ? "… " : "") + display.slice(pWinStart, pMatchStart).trimStart(),
    match: display.slice(pMatchStart, pMatchEnd),
    after: display.slice(pMatchEnd, pWinEnd).trimEnd() + (winEnd < raw.length ? " …" : ""),
    stepHe: seg.step_he ?? "",
  };
}

function lookupTermInConcordanceDoc(
  doc: ConcordanceTermsDocumentLike,
  stem: string,
): ConcordanceTermEntryInput | null {
  const termsField = doc.terms;
  if (termsField !== undefined && !Array.isArray(termsField)) {
    const rec = termsField as Readonly<
      Record<string, ConcordanceTermEntryInput | readonly ConcordanceIndexOccurrenceInput[]>
    >;
    const direct = rec[stem];
    if (direct !== undefined) {
      if (Array.isArray(direct)) {
        return {
          stem,
          occurrences: direct as readonly ConcordanceIndexOccurrenceInput[],
        };
      }
      return direct as ConcordanceTermEntryInput;
    }
  }

  const list: readonly ConcordanceTermEntryInput[] = Array.isArray(termsField)
    ? (termsField as readonly ConcordanceTermEntryInput[])
    : (doc.entries ?? []);
  for (const item of list) {
    const key = normalizeHebrewQuotes(stripHebrewDiacritics(item.stem || item.term_he || ""));
    if (key === stem || foldFinalHebrewLetters(key) === foldFinalHebrewLetters(stem)) {
      return item;
    }
  }
  return null;
}

/**
 * Search offline *Shem MiShmuel* corpus self-concordance across the active
 * `Maamar`, cached shards, `concordance_terms.json`, and `topics.json` glossary.
 */
export function searchCorpusConcordance(
  rawWord: string,
  options?: SearchCorpusConcordanceOptions,
): CorpusConcordanceResult {
  const candidates = generateHebrewLookupCandidates(rawWord);
  if (candidates.length === 0) {
    return {
      queryWord: rawWord,
      candidates: [],
      topicMatches: [],
      hits: [],
      totalIndexFrequency: 0,
    };
  }

  const maxHits = Math.max(1, options?.maxHits ?? 20);
  const radius = Math.max(30, options?.snippetRadius ?? 75);
  const showNikud = options?.showNikud !== false;
  const currentId = options?.currentMaamar?.maamar_id ?? "";

  const candidateStems = new Set<string>();
  const candidateSkeletons = new Set<string>();
  for (const c of candidates) {
    if (c.kind === "surface_pointed") continue;
    const pure = c.unpointed.replace(/[^\u05D0-\u05EA]/g, "");
    if (pure.length >= 2) {
      candidateStems.add(pure);
      candidateStems.add(foldFinalHebrewLetters(pure));
      if (pure.length >= 3) {
        candidateSkeletons.add(hebrewConsonantSkeleton(pure));
      }
    }
  }

  // Match Topics glossary entries whose `term_he` or `aliases_he` match any candidate stem
  const topicMatches: TopicItem[] = [];
  if (options?.topicsDoc !== null && options?.topicsDoc !== undefined) {
    for (const topic of options.topicsDoc.topics) {
      const names = [topic.term_he, ...(topic.aliases_he ?? [])];
      const matchesTopic = names.some((nm) => {
        const norm = foldFinalHebrewLetters(
          normalizeHebrewQuotes(stripHebrewDiacritics(nm)).replace(/[^\u05D0-\u05EA\s]/g, "").trim(),
        );
        if (!norm) return false;
        if (candidateStems.has(norm)) return true;
        const words = norm.split(/\s+/);
        return words.length === 1 && words[0] !== undefined && candidateStems.has(words[0]);
      });
      if (matchesTopic) {
        topicMatches.push(topic);
      }
    }
  }

  const hits: CorpusConcordanceHit[] = [];
  const seenLocs = new Set<string>();

  const scanMaamar = (maamar: Maamar, source: "current_maamar" | "cached_shard"): void => {
    for (const seg of maamar.segments) {
      if (hits.length >= maxHits) return;
      const locKey = `${maamar.maamar_id}:${String(seg.seg_index)}`;
      if (seenLocs.has(locKey)) continue;
      const snip = extractConcordanceSnippetFromSegment(
        maamar,
        seg.seg_index,
        candidateStems,
        candidateSkeletons,
        showNikud,
        radius,
      );
      if (snip !== null) {
        seenLocs.add(locKey);
        hits.push({
          maamarId: maamar.maamar_id,
          segIndex: seg.seg_index,
          matchedStem: candidates[0]?.unpointed ?? rawWord,
          matchedSurface: snip.surface,
          before: snip.before,
          match: snip.match,
          after: snip.after,
          stepHe: snip.stepHe,
          isCurrentMaamar: maamar.maamar_id === currentId,
          source,
        });
      }
    }
  };

  if (options?.currentMaamar !== null && options?.currentMaamar !== undefined) {
    scanMaamar(options.currentMaamar, "current_maamar");
  }

  const cachedById = new Map<string, Maamar>();
  if (options?.currentMaamar !== null && options?.currentMaamar !== undefined) {
    cachedById.set(options.currentMaamar.maamar_id, options.currentMaamar);
  }
  for (const m of options?.cachedMaamarim ?? []) {
    cachedById.set(m.maamar_id, m);
  }

  let totalIndexFrequency = 0;
  if (options?.concordanceIndex !== null && options?.concordanceIndex !== undefined) {
    const maamarIdTable = options.concordanceIndex.maamar_ids ?? [];
    for (const cand of candidates) {
      if (cand.kind === "surface_pointed") continue;
      const entry = lookupTermInConcordanceDoc(options.concordanceIndex, cand.unpointed);
      if (entry === null) continue;
      totalIndexFrequency += entry.count ?? entry.df ?? entry.occurrences.length;

      for (const rawOcc of entry.occurrences) {
        if (hits.length >= maxHits) break;
        let maamarId: string;
        let segIndex: number;
        let preSnippet: string;
        let preStep = "";

        if (Array.isArray(rawOcc)) {
          const tuple = rawOcc as readonly [number | string, number, string?];
          const first = tuple[0];
          maamarId =
            typeof first === "number" ? (maamarIdTable[first] ?? "") : first;
          segIndex = tuple[1];
          preSnippet = typeof tuple[2] === "string" ? tuple[2] : "";
        } else {
          const occObj = rawOcc as ConcordanceIndexOccurrenceInput;
          maamarId =
            occObj.maamar_id ??
            (occObj.maamar_idx !== undefined ? (maamarIdTable[occObj.maamar_idx] ?? "") : "");
          segIndex = occObj.seg_index;
          preSnippet = occObj.snippet_he ?? "";
          preStep = occObj.step_he ?? "";
        }

        if (!maamarId || segIndex < 1) continue;
        const locKey = `${maamarId}:${String(segIndex)}`;
        if (seenLocs.has(locKey)) continue;

        const loadedShard = cachedById.get(maamarId);
        if (loadedShard !== undefined) {
          const snip = extractConcordanceSnippetFromSegment(
            loadedShard,
            segIndex,
            candidateStems,
            candidateSkeletons,
            showNikud,
            radius,
          );
          if (snip !== null) {
            seenLocs.add(locKey);
            hits.push({
              maamarId,
              segIndex,
              matchedStem: cand.unpointed,
              matchedSurface: snip.surface,
              before: snip.before,
              match: snip.match,
              after: snip.after,
              stepHe: snip.stepHe,
              isCurrentMaamar: maamarId === currentId,
              source: "concordance_index",
            });
            continue;
          }
        }

        seenLocs.add(locKey);
        hits.push({
          maamarId,
          segIndex,
          matchedStem: cand.unpointed,
          matchedSurface: cand.form,
          before: preSnippet,
          match: preSnippet ? "" : cand.form,
          after: "",
          stepHe: preStep,
          isCurrentMaamar: maamarId === currentId,
          source: "concordance_index",
        });
      }
    }
  }

  // Scan remaining cached shards if quota remains
  for (const m of options?.cachedMaamarim ?? []) {
    if (hits.length >= maxHits) break;
    if (m.maamar_id === currentId) continue;
    scanMaamar(m, "cached_shard");
  }

  return {
    queryWord: rawWord,
    candidates,
    topicMatches,
    hits,
    totalIndexFrequency: Math.max(totalIndexFrequency, hits.length),
  };
}

/* --------------------------------------------------------------------------
   3. Strict Zero-DOM Sefaria HTML & URL Sanitization (Zero XSS)
   -------------------------------------------------------------------------- */

const SEFARIA_ORIGIN = "https://www.sefaria.org";
const SAFE_RELATIVE_SEFARIA_PATH_RE = /^\/[A-Za-z0-9_.,:;()'%/-]+$/;

/**
 * Validate and canonicalize a Sefaria URL.
 *
 * Accepts ONLY:
 *   - `https://www.sefaria.org/...` or `https://sefaria.org/...` (normalized to `www.sefaria.org`),
 *     with no credentials (`username`/`password`) and no control characters.
 *   - Safe relative Sefaria ref/topic paths starting with single `/` (e.g. `"/Berakhot.17a"`).
 *
 * Rejects `javascript:`, `data:`, `vbscript:`, `http:`, `//evil.com`, and all external hosts.
 */
function hasAsciiControlChar(s: string): boolean {
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c <= 0x1f || c === 0x7f) return true;
  }
  return false;
}

export function validateSefariaUrl(rawUrl: string | null | undefined): string | null {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed || hasAsciiControlChar(trimmed)) return null;

  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
    if (!SAFE_RELATIVE_SEFARIA_PATH_RE.test(trimmed)) return null;
    try {
      const resolved = new URL(trimmed, SEFARIA_ORIGIN);
      if (resolved.origin !== SEFARIA_ORIGIN) return null;
      return resolved.href;
    } catch {
      return null;
    }
  }

  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "https:") return null;
    if (parsed.username !== "" || parsed.password !== "") return null;
    const host = parsed.hostname.toLowerCase();
    if (host !== "www.sefaria.org" && host !== "sefaria.org") return null;
    parsed.hostname = "www.sefaria.org";
    return parsed.href;
  } catch {
    return null;
  }
}

export type SafeSefariaRunKind = "text" | "italic" | "bold" | "link";

export interface SafeSefariaTextRun {
  readonly kind: SafeSefariaRunKind;
  readonly text: string;
  readonly href?: string;
}

const NAMED_HTML_ENTITIES: Readonly<Record<string, string>> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  "#39": "'",
  nbsp: " ",
  ndash: "–",
  mdash: "—",
  hellip: "…",
  rsquo: "’",
  lsquo: "‘",
  rdquo: "”",
  ldquo: "“",
  rlm: "",
  lrm: "",
  zwj: "",
  zwnj: "",
};

/** Decode standard HTML named, decimal, and hex entities safely without touching the DOM. */
export function decodeHtmlEntitiesSafe(input: string): string {
  if (!input.includes("&")) return input;
  return input.replace(/&(?:#(\d{1,7})|#x([0-9a-fA-F]{1,6})|([a-zA-Z0-9]+));/g, (full, dec, hex, named) => {
    if (typeof dec === "string" && dec !== "") {
      const cp = Number.parseInt(dec, 10);
      return isSafeDecodedCodePoint(cp) ? String.fromCodePoint(cp) : "";
    }
    if (typeof hex === "string" && hex !== "") {
      const cp = Number.parseInt(hex, 16);
      return isSafeDecodedCodePoint(cp) ? String.fromCodePoint(cp) : "";
    }
    if (typeof named === "string") {
      const mapped = NAMED_HTML_ENTITIES[named.toLowerCase()];
      if (mapped !== undefined) return mapped;
    }
    return full;
  });
}

function isSafeDecodedCodePoint(cp: number): boolean {
  if (!Number.isInteger(cp) || cp < 0x20 || cp > 0x10ffff) {
    return cp === 0x09 || cp === 0x0a;
  }
  // Exclude UTF-16 surrogates and C1 control block
  if (cp >= 0xd800 && cp <= 0xdfff) return false;
  if (cp >= 0x7f && cp <= 0x9f) return false;
  return true;
}

const FORBIDDEN_CONTAINER_BLOCK_RE =
  /<(script|style|iframe|object|embed|svg|math|template|noscript|form|button|input|textarea)\b[^>]*>[\s\S]*?<\/\1\s*>/gi;
const FORBIDDEN_OPEN_OR_SELF_TAG_RE =
  /<\/?(?:script|style|iframe|object|embed|svg|math|template|noscript|form|button|input|textarea)\b[^>]*>/gi;

function extractHrefAttribute(attrString: string): string | null {
  const m = /\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+))/i.exec(attrString);
  if (m === null) return null;
  const raw = m[1] ?? m[2] ?? m[3] ?? "";
  return validateSefariaUrl(decodeHtmlEntitiesSafe(raw));
}

/**
 * Sanitize untrusted Sefaria HTML into declarative `SafeSefariaTextRun[]` tokens
 * (`text`, `italic`, `bold`, and host-validated `https://www.sefaria.org/...` `link`s)
 * suitable for pure React JSX rendering with zero `innerHTML`.
 */
export function sanitizeSefariaHtmlToRuns(rawHtml: string | null | undefined): readonly SafeSefariaTextRun[] {
  if (!rawHtml || typeof rawHtml !== "string") return [];

  let cleaned = rawHtml
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(FORBIDDEN_CONTAINER_BLOCK_RE, " ")
    .replace(FORBIDDEN_OPEN_OR_SELF_TAG_RE, " ");

  // Handle unclosed `<script...` / `<style...` tails defensively
  const danglingForbidden = /<(?:script|style|iframe|object)\b/i.exec(cleaned);
  if (danglingForbidden !== null) {
    cleaned = cleaned.slice(0, danglingForbidden.index);
  }

  const runs: SafeSefariaTextRun[] = [];
  let italicDepth = 0;
  let boldDepth = 0;
  const linkStack: (string | null)[] = [];

  const pushText = (rawSegment: string): void => {
    if (!rawSegment) return;
    const decoded = stripZeroWidthAndControls(decodeHtmlEntitiesSafe(rawSegment))
      .replace(/[ \t\r\n]+/g, " ");
    if (!decoded) return;

    const activeHref = findActiveHref(linkStack);
    const kind: SafeSefariaRunKind =
      activeHref !== null
        ? "link"
        : boldDepth > 0
          ? "bold"
          : italicDepth > 0
            ? "italic"
            : "text";

    const prev = runs[runs.length - 1];
    if (
      prev?.kind === kind &&
      (prev.href ?? null) === activeHref
    ) {
      const merged = (prev.text + decoded).replace(/ {2,}/g, " ");
      runs[runs.length - 1] =
        activeHref !== null ? { kind, text: merged, href: activeHref } : { kind, text: merged };
      return;
    }

    runs.push(
      activeHref !== null ? { kind, text: decoded, href: activeHref } : { kind, text: decoded },
    );
  };

  const tagRegex = /<(\/?)([a-zA-Z0-9:-]+)([^>]*)>/g;
  let lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = tagRegex.exec(cleaned)) !== null) {
    if (m.index > lastIndex) {
      pushText(cleaned.slice(lastIndex, m.index));
    }
    const isClose = m[1] === "/";
    const tagName = (m[2] ?? "").toLowerCase();
    const attrs = m[3] ?? "";

    if (tagName === "br" || tagName === "p" || tagName === "div" || tagName === "li") {
      pushText(" ");
    } else if (tagName === "i" || tagName === "em") {
      italicDepth = isClose ? Math.max(0, italicDepth - 1) : italicDepth + 1;
    } else if (tagName === "b" || tagName === "strong") {
      boldDepth = isClose ? Math.max(0, boldDepth - 1) : boldDepth + 1;
    } else if (tagName === "a") {
      if (isClose) {
        if (linkStack.length > 0) linkStack.pop();
      } else {
        linkStack.push(extractHrefAttribute(attrs));
      }
    }
    lastIndex = m.index + m[0].length;
  }

  if (lastIndex < cleaned.length) {
    pushText(cleaned.slice(lastIndex));
  }

  // Trim leading/trailing whitespace on outer runs
  const first = runs[0];
  if (first !== undefined) {
    const t = first.text.trimStart();
    runs[0] = first.href !== undefined ? { ...first, text: t } : { kind: first.kind, text: t };
  }
  const last = runs[runs.length - 1];
  if (last !== undefined) {
    const t = last.text.trimEnd();
    runs[runs.length - 1] = last.href !== undefined ? { ...last, text: t } : { kind: last.kind, text: t };
  }

  return runs.filter((r) => r.text.length > 0);
}

function stripZeroWidthAndControls(s: string): string {
  let out = "";
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (
      (c <= 0x1f && c !== 0x09 && c !== 0x0a && c !== 0x0d) ||
      c === 0x7f ||
      (c >= 0x200b && c <= 0x200f) ||
      c === 0xfeff
    ) {
      continue;
    }
    out += s[i] ?? "";
  }
  return out;
}

function findActiveHref(stack: readonly (string | null)[]): string | null {
  for (let i = stack.length - 1; i >= 0; i--) {
    const h = stack[i];
    if (h !== null && h !== undefined) return h;
  }
  return null;
}

/** Sanitize untrusted Sefaria HTML to normalized plain text. */
export function sanitizeSefariaHtmlToPlainText(rawHtml: string | null | undefined): string {
  const runs = sanitizeSefariaHtmlToRuns(rawHtml);
  return runs
    .map((r) => r.text)
    .join("")
    .replace(/\s+/g, " ")
    .trim();
}

/* --------------------------------------------------------------------------
   4. Sefaria Words & Topics API Builders, Schema Parsers & LRU Client
   -------------------------------------------------------------------------- */

export function buildSefariaWordsUrl(word: string, lookupRef?: string): string {
  const encodedWord = encodeURIComponent(word.trim());
  const base = `${SEFARIA_ORIGIN}/api/words/${encodedWord}`;
  const ref = (lookupRef || "").trim();
  if (!ref) return base;
  return `${base}?lookup_ref=${encodeURIComponent(ref)}`;
}

export function buildSefariaTopicUrl(slug: string): string {
  return `${SEFARIA_ORIGIN}/api/topics/${encodeURIComponent(slug.trim())}`;
}

export interface SefariaLexiconSense {
  readonly number?: string;
  readonly grammarForm?: string;
  readonly definitionText: string;
  readonly definitionRuns: readonly SafeSefariaTextRun[];
  readonly notesText?: string;
  readonly children: readonly SefariaLexiconSense[];
}

export interface SefariaLexiconEntry {
  readonly headword: string;
  readonly lexiconName: string;
  readonly languageCode?: string;
  readonly morphology?: string;
  readonly senses: readonly SefariaLexiconSense[];
  readonly derivativesText?: string;
  readonly attributionUrl: string;
}

export interface SefariaTopicSummary {
  readonly slug: string;
  readonly titleHe: string;
  readonly titleEn: string;
  readonly descriptionHe: string;
  readonly descriptionEn: string;
  readonly birthYear?: number;
  readonly deathYear?: number;
  readonly sefariaUrl: string;
}

function isPlainRecord(val: unknown): val is Readonly<Record<string, unknown>> {
  return typeof val === "object" && val !== null && !Array.isArray(val);
}

function readSafeString(obj: Readonly<Record<string, unknown>>, key: string): string {
  const v = obj[key];
  return typeof v === "string" ? sanitizeSefariaHtmlToPlainText(v) : "";
}

function parseLexiconSenseNode(raw: unknown, depth = 0): SefariaLexiconSense | null {
  if (!isPlainRecord(raw) || depth > 5) return null;

  const rawDef = typeof raw["definition"] === "string" ? raw["definition"] : "";
  const definitionRuns = sanitizeSefariaHtmlToRuns(rawDef);
  const definitionText = definitionRuns.map((r) => r.text).join("").replace(/\s+/g, " ").trim();

  const grammarRec = isPlainRecord(raw["grammar"]) ? raw["grammar"] : null;
  const grammarParts: string[] = [];
  if (grammarRec !== null) {
    for (const k of ["verbal_stem", "binyan_form", "pos", "gender", "number"]) {
      const s = readSafeString(grammarRec, k);
      if (s) grammarParts.push(s);
    }
  }
  const grammarForm = grammarParts.join(" · ");
  const numStr = readSafeString(raw, "number");
  const notesText = readSafeString(raw, "notes");

  const rawChildren = Array.isArray(raw["senses"]) ? raw["senses"] : [];
  const children: SefariaLexiconSense[] = [];
  for (const ch of rawChildren) {
    const parsed = parseLexiconSenseNode(ch, depth + 1);
    if (parsed !== null) children.push(parsed);
  }

  if (!definitionText && children.length === 0 && !notesText) {
    return null;
  }

  return {
    ...(numStr ? { number: numStr } : {}),
    ...(grammarForm ? { grammarForm } : {}),
    definitionText,
    definitionRuns,
    ...(notesText ? { notesText } : {}),
    children,
  };
}

/** Parse and sanitize a raw JSON response from `https://www.sefaria.org/api/words/<word>`. */
export function parseSefariaWordsPayload(
  payload: unknown,
  fallbackWord = "",
): readonly SefariaLexiconEntry[] {
  if (!Array.isArray(payload)) return [];
  const entries: SefariaLexiconEntry[] = [];

  for (const item of payload) {
    if (!isPlainRecord(item)) continue;
    const headword =
      readSafeString(item, "headword") ||
      (Array.isArray(item["alt_headwords"]) && typeof item["alt_headwords"][0] === "string"
        ? sanitizeSefariaHtmlToPlainText(item["alt_headwords"][0])
        : "") ||
      sanitizeSefariaHtmlToPlainText(fallbackWord);
    const lexiconName = readSafeString(item, "parent_lexicon") || "Sefaria Lexicon";
    const languageCode = readSafeString(item, "language_code");

    const content = isPlainRecord(item["content"]) ? item["content"] : null;
    const morphology = content !== null ? readSafeString(content, "morphology") : "";
    const sensesRaw = content !== null && Array.isArray(content["senses"]) ? content["senses"] : [];
    const senses: SefariaLexiconSense[] = [];
    for (const sr of sensesRaw) {
      const parsed = parseLexiconSenseNode(sr, 0);
      if (parsed !== null) senses.push(parsed);
    }

    // Some entries store a flat definition directly under `content.definition`
    if (senses.length === 0 && content !== null && typeof content["definition"] === "string") {
      const direct = parseLexiconSenseNode(content, 0);
      if (direct !== null) senses.push(direct);
    }

    const derivativesText = readSafeString(item, "derivatives");
    if (!headword || (senses.length === 0 && !derivativesText)) continue;

    const rawUrl = typeof item["url"] === "string" ? validateSefariaUrl(item["url"]) : null;
    const attributionUrl =
      rawUrl ?? `${SEFARIA_ORIGIN}/word/${encodeURIComponent(headword)}`;

    entries.push({
      headword,
      lexiconName,
      ...(languageCode ? { languageCode } : {}),
      ...(morphology ? { morphology } : {}),
      senses,
      ...(derivativesText ? { derivativesText } : {}),
      attributionUrl,
    });
  }

  return entries;
}

/** Parse and sanitize a raw JSON response from `https://www.sefaria.org/api/topics/<slug>`. */
export function parseSefariaTopicPayload(payload: unknown): SefariaTopicSummary | null {
  if (!isPlainRecord(payload)) return null;
  const slug = readSafeString(payload, "slug");
  if (!slug) return null;

  const primaryTitle = isPlainRecord(payload["primaryTitle"]) ? payload["primaryTitle"] : null;
  const titleHe =
    (primaryTitle !== null ? readSafeString(primaryTitle, "he") : "") ||
    readSafeString(payload, "heTitle");
  const titleEn =
    (primaryTitle !== null ? readSafeString(primaryTitle, "en") : "") ||
    readSafeString(payload, "enTitle");

  const desc = isPlainRecord(payload["description"]) ? payload["description"] : null;
  const descriptionHe = desc !== null ? readSafeString(desc, "he") : "";
  const descriptionEn = desc !== null ? readSafeString(desc, "en") : "";

  const props = isPlainRecord(payload["properties"]) ? payload["properties"] : null;
  const birthVal = extractYearProperty(props, "birthYear") ?? (typeof payload["birthYear"] === "number" ? payload["birthYear"] : undefined);
  const deathVal = extractYearProperty(props, "deathYear") ?? (typeof payload["deathYear"] === "number" ? payload["deathYear"] : undefined);

  if (!titleHe && !titleEn) return null;

  return {
    slug,
    titleHe: titleHe || titleEn,
    titleEn: titleEn || titleHe,
    descriptionHe,
    descriptionEn,
    ...(birthVal !== undefined && Number.isFinite(birthVal) ? { birthYear: Math.trunc(birthVal) } : {}),
    ...(deathVal !== undefined && Number.isFinite(deathVal) ? { deathYear: Math.trunc(deathVal) } : {}),
    sefariaUrl: `${SEFARIA_ORIGIN}/topics/${encodeURIComponent(slug)}`,
  };
}

function extractYearProperty(
  props: Readonly<Record<string, unknown>> | null,
  key: string,
): number | undefined {
  if (props === null) return undefined;
  const entry = props[key];
  if (typeof entry === "number" && Number.isFinite(entry)) return entry;
  if (isPlainRecord(entry)) {
    const val = entry["value"];
    if (typeof val === "number" && Number.isFinite(val)) return val;
    if (typeof val === "string" && /^-?\d+$/.test(val.trim())) return Number.parseInt(val.trim(), 10);
  }
  return undefined;
}

export interface MinimalFetchResponse {
  readonly ok: boolean;
  readonly status: number;
  json(): Promise<unknown>;
}

export type SefariaFetchFn = (
  url: string,
  init?: { readonly signal?: AbortSignal | undefined; readonly headers?: Readonly<Record<string, string>> | undefined },
) => Promise<MinimalFetchResponse>;

export type SefariaWordLookupResult =
  | {
      readonly status: "ok";
      readonly queryWord: string;
      readonly matchedCandidate: string;
      readonly entries: readonly SefariaLexiconEntry[];
      readonly fromCache: boolean;
    }
  | {
      readonly status: "not_found";
      readonly queryWord: string;
      readonly triedCandidates: readonly string[];
      readonly entries: readonly [];
      readonly fromCache: boolean;
    }
  | {
      readonly status: "offline";
      readonly queryWord: string;
      readonly entries: readonly [];
      readonly errorMessage: string;
    }
  | {
      readonly status: "aborted";
      readonly queryWord: string;
      readonly entries: readonly [];
    };

export type SefariaTopicLookupResult =
  | { readonly status: "ok"; readonly slug: string; readonly topic: SefariaTopicSummary; readonly fromCache: boolean }
  | { readonly status: "not_found"; readonly slug: string; readonly topic: null; readonly fromCache: boolean }
  | { readonly status: "offline"; readonly slug: string; readonly topic: null; readonly errorMessage: string }
  | { readonly status: "aborted"; readonly slug: string; readonly topic: null };

export interface SefariaWordLookupOptions {
  readonly lookupRef?: string | undefined;
  readonly signal?: AbortSignal | undefined;
  readonly maxCandidateProbes?: number | undefined;
}

export interface SefariaLookupClient {
  lookupWord(word: string, options?: SefariaWordLookupOptions): Promise<SefariaWordLookupResult>;
  lookupTopic(slug: string, options?: { readonly signal?: AbortSignal | undefined }): Promise<SefariaTopicLookupResult>;
  clearCache(): void;
  cacheSize(): { readonly words: number; readonly topics: number };
}

class BoundedLruCache<K, V> {
  readonly #maxEntries: number;
  readonly #map = new Map<K, V>();

  constructor(maxEntries: number) {
    this.#maxEntries = Math.max(1, maxEntries);
  }

  get(key: K): V | undefined {
    const val = this.#map.get(key);
    if (val === undefined) return undefined;
    // Refresh recency
    this.#map.delete(key);
    this.#map.set(key, val);
    return val;
  }

  set(key: K, value: V): void {
    if (this.#map.has(key)) {
      this.#map.delete(key);
    } else if (this.#map.size >= this.#maxEntries) {
      const oldestKey = this.#map.keys().next().value;
      if (oldestKey !== undefined) {
        this.#map.delete(oldestKey);
      }
    }
    this.#map.set(key, value);
  }

  clear(): void {
    this.#map.clear();
  }

  get size(): number {
    return this.#map.size;
  }
}

function isSignalAborted(signal?: AbortSignal): boolean {
  return signal?.aborted === true;
}

function isAbortError(err: unknown, signal?: AbortSignal): boolean {
  if (isSignalAborted(signal)) return true;
  if (err instanceof Error && err.name === "AbortError") return true;
  return false;
}

function isBrowserExplicitlyOffline(): boolean {
  const nav = (globalThis as { readonly navigator?: { readonly onLine?: boolean } }).navigator;
  return nav?.onLine === false;
}

function getDefaultFetch(): SefariaFetchFn | null {
  const fn = (globalThis as { readonly fetch?: unknown }).fetch;
  return typeof fn === "function" ? (fn.bind(globalThis) as SefariaFetchFn) : null;
}

/**
 * Create a live Sefaria Words & Topics lookup client with bounded LRU caching,
 * `AbortSignal` support, multi-candidate proclitic fallback, strict sanitization,
 * and clean offline degradation (transient network errors are never negative-cached).
 */
export function createSefariaLookupClient(config?: {
  readonly maxCacheEntries?: number | undefined;
  readonly fetchImpl?: SefariaFetchFn | undefined;
  readonly timeoutMs?: number | undefined;
}): SefariaLookupClient {
  const maxEntries = config?.maxCacheEntries ?? 256;
  const timeoutMs = config?.timeoutMs ?? 8000;
  const wordCache = new BoundedLruCache<string, readonly SefariaLexiconEntry[]>(maxEntries);
  const topicCache = new BoundedLruCache<string, SefariaTopicSummary | null>(maxEntries);

  async function fetchJsonWithTimeout(
    url: string,
    callerSignal?: AbortSignal,
  ): Promise<{ readonly kind: "ok"; readonly data: unknown } | { readonly kind: "not_found" } | { readonly kind: "aborted" } | { readonly kind: "offline"; readonly message: string }> {
    if (callerSignal?.aborted === true) {
      return { kind: "aborted" };
    }
    if (isBrowserExplicitlyOffline()) {
      return { kind: "offline", message: "Browser is offline" };
    }
    const fetchFn = config?.fetchImpl ?? getDefaultFetch();
    if (fetchFn === null) {
      return { kind: "offline", message: "Fetch API unavailable" };
    }

    const controller = new AbortController();
    const timeoutBox = { fired: false };
    const onCallerAbort = (): void => {
      controller.abort();
    };
    callerSignal?.addEventListener("abort", onCallerAbort, { once: true });
    const timer =
      timeoutMs > 0
        ? setTimeout(() => {
            timeoutBox.fired = true;
            controller.abort();
          }, timeoutMs)
        : undefined;

    try {
      const resp = await fetchFn(url, {
        signal: controller.signal,
        headers: { Accept: "application/json" },
      });
      if (resp.status === 404) {
        return { kind: "not_found" };
      }
      if (!resp.ok) {
        return { kind: "offline", message: `Sefaria API HTTP ${String(resp.status)}` };
      }
      const data: unknown = await resp.json();
      return { kind: "ok", data };
    } catch (err: unknown) {
      if (!timeoutBox.fired && isAbortError(err, callerSignal)) {
        return { kind: "aborted" };
      }
      const msg = timeoutBox.fired
        ? "Sefaria API request timed out"
        : err instanceof Error
          ? err.message
          : "Network request failed";
      return { kind: "offline", message: msg };
    } finally {
      if (timer !== undefined) clearTimeout(timer);
      callerSignal?.removeEventListener("abort", onCallerAbort);
    }
  }

  return {
    async lookupWord(
      word: string,
      options?: SefariaWordLookupOptions,
    ): Promise<SefariaWordLookupResult> {
      if (isSignalAborted(options?.signal)) {
        return { status: "aborted", queryWord: word, entries: [] };
      }

      const candidates = generateHebrewLookupCandidates(word);
      if (candidates.length === 0) {
        return {
          status: "not_found",
          queryWord: word,
          triedCandidates: [],
          entries: [],
          fromCache: true,
        };
      }

      const maxProbes = Math.max(1, options?.maxCandidateProbes ?? 4);
      const refScope = (options?.lookupRef || "").trim();
      const probes = candidates.slice(0, maxProbes);
      const triedCandidates: string[] = [];
      let allFromCache = true;

      for (const cand of probes) {
        if (isSignalAborted(options?.signal)) {
          return { status: "aborted", queryWord: word, entries: [] };
        }
        triedCandidates.push(cand.form);
        const cacheKey = `${cand.form}|${refScope}`;
        const cached = wordCache.get(cacheKey);
        if (cached !== undefined) {
          if (cached.length > 0) {
            return {
              status: "ok",
              queryWord: word,
              matchedCandidate: cand.form,
              entries: cached,
              fromCache: true,
            };
          }
          continue;
        }

        allFromCache = false;
        const url = buildSefariaWordsUrl(cand.form, refScope);
        const fetched = await fetchJsonWithTimeout(url, options?.signal);

        if (fetched.kind === "aborted") {
          return { status: "aborted", queryWord: word, entries: [] };
        }
        if (fetched.kind === "offline") {
          // Never negative-cache network/offline failures
          return {
            status: "offline",
            queryWord: word,
            entries: [],
            errorMessage: fetched.message,
          };
        }
        if (fetched.kind === "not_found") {
          wordCache.set(cacheKey, []);
          continue;
        }

        const parsed = parseSefariaWordsPayload(fetched.data, cand.form);
        wordCache.set(cacheKey, parsed);
        if (parsed.length > 0) {
          return {
            status: "ok",
            queryWord: word,
            matchedCandidate: cand.form,
            entries: parsed,
            fromCache: false,
          };
        }
      }

      return {
        status: "not_found",
        queryWord: word,
        triedCandidates,
        entries: [],
        fromCache: allFromCache,
      };
    },

    async lookupTopic(
      slug: string,
      options?: { readonly signal?: AbortSignal | undefined },
    ): Promise<SefariaTopicLookupResult> {
      const cleanSlug = slug.trim();
      if (!cleanSlug) {
        return { status: "not_found", slug: cleanSlug, topic: null, fromCache: true };
      }
      if (options?.signal?.aborted === true) {
        return { status: "aborted", slug: cleanSlug, topic: null };
      }

      if (topicCache.get(cleanSlug) !== undefined) {
        const hit = topicCache.get(cleanSlug) ?? null;
        return hit !== null
          ? { status: "ok", slug: cleanSlug, topic: hit, fromCache: true }
          : { status: "not_found", slug: cleanSlug, topic: null, fromCache: true };
      }

      const url = buildSefariaTopicUrl(cleanSlug);
      const fetched = await fetchJsonWithTimeout(url, options?.signal);
      if (fetched.kind === "aborted") {
        return { status: "aborted", slug: cleanSlug, topic: null };
      }
      if (fetched.kind === "offline") {
        return { status: "offline", slug: cleanSlug, topic: null, errorMessage: fetched.message };
      }
      if (fetched.kind === "not_found") {
        topicCache.set(cleanSlug, null);
        return { status: "not_found", slug: cleanSlug, topic: null, fromCache: false };
      }

      const parsed = parseSefariaTopicPayload(fetched.data);
      topicCache.set(cleanSlug, parsed);
      if (parsed === null) {
        return { status: "not_found", slug: cleanSlug, topic: null, fromCache: false };
      }
      return { status: "ok", slug: cleanSlug, topic: parsed, fromCache: false };
    },

    clearCache(): void {
      wordCache.clear();
      topicCache.clear();
    },

    cacheSize(): { readonly words: number; readonly topics: number } {
      return { words: wordCache.size, topics: topicCache.size };
    },
  };
}

export const defaultSefariaLookupClient: SefariaLookupClient = createSefariaLookupClient();
