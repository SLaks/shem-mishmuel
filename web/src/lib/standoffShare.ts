/**
 * Zero-Backend Standoff *Chavrusa* Annotation Layer (`standoffShare.ts`).
 *
 * Implements W3C Web Annotation `TextQuoteSelector` standoff packs compressed
 * client-side via the native Web Streams `CompressionStream('gzip')` /
 * `DecompressionStream('gzip')` APIs + URL-safe base64url (`#layer=...`),
 * with strict size caps, streaming decompression-bomb protection, schema
 * validation, and nikud/typo-resilient consonantal text re-anchoring.
 */

import {
  foldFinalHebrewLetters,
  normalizeHebrewQuotes,
  stripHebrewDiacritics,
} from "./diyukDiff.ts";
import { parseReadingLensToken, type ReadingLensLevel } from "./readingLens.ts";

export const LAYER_HASH_KEY = "layer";
export const LAYER_HASH_PREFIX = "#layer=";

/** Maximum accepted base64url characters for an incoming `#layer=...` hash payload. */
export const MAX_ENCODED_LAYER_CHARS = 8192;
/** Maximum allowed decompressed UTF-8 JSON bytes (aborts streaming gunzip immediately on overflow). */
export const MAX_DECOMPRESSED_LAYER_BYTES = 32768;
/** Maximum annotations per shared Chavrusa pack. */
export const MAX_LAYER_ANNOTATIONS = 64;
export const MAX_SELECTOR_EXACT_CHARS = 600;
export const MAX_SELECTOR_CONTEXT_CHARS = 80;
export const MAX_ANNOTATION_NOTE_CHARS = 500;

export type StandoffHighlightTier =
  | "key_phrase"
  | "core_yesod"
  | "question"
  | "note";

export const VALID_STANDOFF_TIERS: ReadonlySet<StandoffHighlightTier> = new Set([
  "key_phrase",
  "core_yesod",
  "question",
  "note",
]);

/** W3C Web Annotation `TextQuoteSelector` model. */
export interface TextQuoteSelector {
  readonly type: "TextQuoteSelector";
  readonly exact: string;
  readonly prefix?: string;
  readonly suffix?: string;
}

export interface StandoffAnnotation {
  readonly id: string;
  readonly segIndex: number;
  readonly tier: StandoffHighlightTier;
  readonly selector: TextQuoteSelector;
  readonly note?: string;
  readonly createdAt?: number;
}

export interface StandoffLayerPack {
  readonly v: 1;
  readonly maamarId: string;
  readonly lens?: ReadingLensLevel;
  readonly title?: string;
  readonly annotations: readonly StandoffAnnotation[];
}

/* --------------------------------------------------------------------------
   1. Base64url Codec (Pure Uint8Array, Zero Buffer / btoa Stack Limits)
   -------------------------------------------------------------------------- */

const BASE64URL_ALPHABET =
  "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";

const BASE64URL_LOOKUP: Int16Array = (() => {
  const table = new Int16Array(128).fill(-1);
  for (let i = 0; i < BASE64URL_ALPHABET.length; i++) {
    table[BASE64URL_ALPHABET.charCodeAt(i)] = i;
  }
  // Also tolerate standard base64 '+' and '/' when pasted from external tools
  table["+".charCodeAt(0)] = 62;
  table["/".charCodeAt(0)] = 63;
  return table;
})();

/** Encode a `Uint8Array` into unpadded RFC 4648 §5 `base64url`. */
export function encodeBase64Url(bytes: Uint8Array): string {
  let out = "";
  const len = bytes.length;
  let i = 0;
  while (i + 2 < len) {
    const b0 = bytes[i] ?? 0;
    const b1 = bytes[i + 1] ?? 0;
    const b2 = bytes[i + 2] ?? 0;
    const triple = (b0 << 16) | (b1 << 8) | b2;
    out +=
      (BASE64URL_ALPHABET[(triple >> 18) & 0x3f] ?? "") +
      (BASE64URL_ALPHABET[(triple >> 12) & 0x3f] ?? "") +
      (BASE64URL_ALPHABET[(triple >> 6) & 0x3f] ?? "") +
      (BASE64URL_ALPHABET[triple & 0x3f] ?? "");
    i += 3;
  }
  const rem = len - i;
  if (rem === 1) {
    const b0 = bytes[i] ?? 0;
    out +=
      (BASE64URL_ALPHABET[(b0 >> 2) & 0x3f] ?? "") +
      (BASE64URL_ALPHABET[(b0 << 4) & 0x3f] ?? "");
  } else if (rem === 2) {
    const b0 = bytes[i] ?? 0;
    const b1 = bytes[i + 1] ?? 0;
    const pair = (b0 << 8) | b1;
    out +=
      (BASE64URL_ALPHABET[(pair >> 10) & 0x3f] ?? "") +
      (BASE64URL_ALPHABET[(pair >> 4) & 0x3f] ?? "") +
      (BASE64URL_ALPHABET[(pair << 2) & 0x3f] ?? "");
  }
  return out;
}

/** Decode an unpadded or padded `base64url` string to `Uint8Array`, returning `null` on invalid input. */
export function decodeBase64Url(encoded: string): Uint8Array | null {
  const clean = encoded.trim().replace(/=+$/g, "");
  if (clean.length === 0) return new Uint8Array(0);
  if (clean.length % 4 === 1) return null;

  const outLen = Math.floor((clean.length * 3) / 4);
  const out = new Uint8Array(outLen);
  let outPos = 0;
  let buffer = 0;
  let bits = 0;

  for (let i = 0; i < clean.length; i++) {
    const code = clean.charCodeAt(i);
    if (code >= 128) return null;
    const val = BASE64URL_LOOKUP[code] ?? -1;
    if (val < 0) return null;
    buffer = (buffer << 6) | val;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out[outPos++] = (buffer >> bits) & 0xff;
    }
  }
  return out.subarray(0, outPos);
}

/* --------------------------------------------------------------------------
   2. Native Web Streams Gzip Compression & Bounded Streaming Decompression
   -------------------------------------------------------------------------- */

interface MinimalStreamWriter {
  write(chunk: Uint8Array): Promise<void>;
  close(): Promise<void>;
  abort(reason?: unknown): Promise<void>;
}

interface MinimalStreamReadResult {
  readonly done: boolean;
  readonly value?: Uint8Array;
}

interface MinimalStreamReader {
  read(): Promise<MinimalStreamReadResult>;
  cancel(reason?: unknown): Promise<void>;
}

interface MinimalTransformStream {
  readonly writable: { getWriter(): MinimalStreamWriter };
  readonly readable: { getReader(): MinimalStreamReader };
}

type TransformCtor = new (format: "gzip") => MinimalTransformStream;

function getStreamCtors(): {
  readonly Compression: TransformCtor;
  readonly Decompression: TransformCtor;
} {
  const g = globalThis as unknown as {
    readonly CompressionStream?: TransformCtor;
    readonly DecompressionStream?: TransformCtor;
  };
  if (
    typeof g.CompressionStream !== "function" ||
    typeof g.DecompressionStream !== "function"
  ) {
    throw new Error("Native CompressionStream('gzip') is unavailable in this runtime");
  }
  return {
    Compression: g.CompressionStream,
    Decompression: g.DecompressionStream,
  };
}

function concatByteChunks(chunks: readonly Uint8Array[], totalLength: number): Uint8Array {
  const merged = new Uint8Array(totalLength);
  let offset = 0;
  for (const ch of chunks) {
    merged.set(ch, offset);
    offset += ch.byteLength;
  }
  return merged;
}

async function runTransformStream(
  stream: MinimalTransformStream,
  input: Uint8Array,
  maxOutputBytes: number,
): Promise<Uint8Array> {
  const writer = stream.writable.getWriter();
  const reader = stream.readable.getReader();

  let writeErr: unknown = null;
  const writePromise = (async (): Promise<void> => {
    try {
      await writer.write(input);
      await writer.close();
    } catch (err: unknown) {
      writeErr = err;
    }
  })();

  const chunks: Uint8Array[] = [];
  let totalBytes = 0;
  let overflowed = false;

  try {
    let step = await reader.read();
    while (!step.done) {
      const value = step.value;
      if (value !== undefined && value.byteLength > 0) {
        totalBytes += value.byteLength;
        if (totalBytes > maxOutputBytes) {
          overflowed = true;
          await reader.cancel("Output exceeds maximum allowed byte budget");
          break;
        }
        chunks.push(value);
      }
      step = await reader.read();
    }
  } finally {
    await writePromise;
  }

  if (overflowed) {
    throw new Error(`Decompressed layer exceeds ${String(maxOutputBytes)}-byte limit`);
  }
  if (writeErr !== null) {
    throw writeErr instanceof Error ? writeErr : new Error("Gzip stream failed");
  }

  return concatByteChunks(chunks, totalBytes);
}

/* --------------------------------------------------------------------------
   3. Schema Validation & URL `#layer=...` Serialization
   -------------------------------------------------------------------------- */

function isPlainRecord(val: unknown): val is Readonly<Record<string, unknown>> {
  return typeof val === "object" && val !== null && !Array.isArray(val);
}

const SAFE_MAAMAR_ID_RE = /^[a-z0-9][a-z0-9_-]{0,95}$/i;

/**
 * Validate and normalize an untrusted JSON value into a strict `StandoffLayerPack`.
 * Throws an `Error` with a descriptive reason if any constraint is violated.
 */
export function validateStandoffLayerPack(raw: unknown): StandoffLayerPack {
  if (!isPlainRecord(raw)) {
    throw new Error("Layer payload must be a JSON object");
  }
  if (raw["v"] !== 1) {
    throw new Error("Unsupported standoff layer version (expected v: 1)");
  }
  const maamarId = typeof raw["maamarId"] === "string" ? raw["maamarId"].trim() : "";
  if (!SAFE_MAAMAR_ID_RE.test(maamarId)) {
    throw new Error("Invalid or missing maamarId in standoff layer");
  }

  let lens: ReadingLensLevel | undefined;
  if (raw["lens"] !== undefined && raw["lens"] !== null) {
    const parsedLens = parseReadingLensToken(
      typeof raw["lens"] === "number" || typeof raw["lens"] === "string" ? raw["lens"] : null,
    );
    if (parsedLens === null) {
      throw new Error("Invalid reading lens level in standoff layer");
    }
    lens = parsedLens;
  }

  const title =
    typeof raw["title"] === "string" && raw["title"].trim() !== ""
      ? raw["title"].trim().slice(0, 140)
      : undefined;

  const rawAnnotations: unknown = raw["annotations"];
  if (!Array.isArray(rawAnnotations)) {
    throw new Error("Standoff layer annotations must be an array");
  }
  const annotationList: readonly unknown[] = rawAnnotations;
  if (annotationList.length > MAX_LAYER_ANNOTATIONS) {
    throw new Error(`Standoff layer exceeds max annotations (${String(MAX_LAYER_ANNOTATIONS)})`);
  }

  const annotations: StandoffAnnotation[] = [];
  for (let i = 0; i < annotationList.length; i++) {
    const item: unknown = annotationList[i];
    if (!isPlainRecord(item)) {
      throw new Error(`Annotation at index ${String(i)} must be an object`);
    }
    const id = typeof item["id"] === "string" ? item["id"].trim() : "";
    if (!id || id.length > 64) {
      throw new Error(`Annotation at index ${String(i)} has invalid id`);
    }
    const segIndex = item["segIndex"];
    if (typeof segIndex !== "number" || !Number.isInteger(segIndex) || segIndex < 1 || segIndex > 10000) {
      throw new Error(`Annotation ${id} has invalid segIndex`);
    }
    const tierRaw = item["tier"];
    if (typeof tierRaw !== "string" || !VALID_STANDOFF_TIERS.has(tierRaw as StandoffHighlightTier)) {
      throw new Error(`Annotation ${id} has invalid highlight tier`);
    }
    const tier = tierRaw as StandoffHighlightTier;

    const sel = item["selector"];
    if (!isPlainRecord(sel) || sel["type"] !== "TextQuoteSelector") {
      throw new Error(`Annotation ${id} selector must have type "TextQuoteSelector"`);
    }
    const exact = typeof sel["exact"] === "string" ? sel["exact"].trim() : "";
    if (!exact || exact.length > MAX_SELECTOR_EXACT_CHARS) {
      throw new Error(`Annotation ${id} selector.exact must be 1..${String(MAX_SELECTOR_EXACT_CHARS)} chars`);
    }
    const prefix =
      typeof sel["prefix"] === "string" && sel["prefix"].length > 0
        ? sel["prefix"].slice(-MAX_SELECTOR_CONTEXT_CHARS)
        : undefined;
    const suffix =
      typeof sel["suffix"] === "string" && sel["suffix"].length > 0
        ? sel["suffix"].slice(0, MAX_SELECTOR_CONTEXT_CHARS)
        : undefined;

    const note =
      typeof item["note"] === "string" && item["note"].trim() !== ""
        ? item["note"].trim()
        : undefined;
    if (note !== undefined && note.length > MAX_ANNOTATION_NOTE_CHARS) {
      throw new Error(`Annotation ${id} note exceeds ${String(MAX_ANNOTATION_NOTE_CHARS)} chars`);
    }

    const createdAt =
      typeof item["createdAt"] === "number" && Number.isFinite(item["createdAt"]) && item["createdAt"] >= 0
        ? Math.trunc(item["createdAt"])
        : undefined;

    annotations.push({
      id,
      segIndex,
      tier,
      selector: {
        type: "TextQuoteSelector",
        exact,
        ...(prefix !== undefined ? { prefix } : {}),
        ...(suffix !== undefined ? { suffix } : {}),
      },
      ...(note !== undefined ? { note } : {}),
      ...(createdAt !== undefined ? { createdAt } : {}),
    });
  }

  return {
    v: 1,
    maamarId,
    ...(lens !== undefined ? { lens } : {}),
    ...(title !== undefined ? { title } : {}),
    annotations,
  };
}

/** Extract the raw base64url token from a URL, `#layer=...` hash, or bare token string. */
export function extractLayerTokenFromHash(hashOrUrl: string): string | null {
  const trimmed = hashOrUrl.trim();
  if (!trimmed) return null;

  let fragment = trimmed;
  const hashIdx = trimmed.indexOf("#");
  if (hashIdx >= 0) {
    fragment = trimmed.slice(hashIdx + 1);
  }

  if (fragment.startsWith("layer=")) {
    const val = fragment.slice("layer=".length).split("&")[0] ?? "";
    return val.trim() || null;
  }

  if (fragment.includes("layer=")) {
    const params = new URLSearchParams(fragment);
    const val = params.get(LAYER_HASH_KEY);
    return val !== null && val.trim() !== "" ? val.trim() : null;
  }

  // Accept a bare base64url token directly when no '#' or '=' was included
  if (hashIdx < 0 && !trimmed.includes("=") && !trimmed.includes("/") && /^[A-Za-z0-9_-]+$/.test(trimmed)) {
    return trimmed;
  }
  return null;
}

/**
 * Validate, UTF-8 serialize, gzip-compress via `CompressionStream('gzip')`, and
 * encode a `StandoffLayerPack` as `#layer=<base64url>`.
 */
export async function encodeStandoffLayerToHash(pack: StandoffLayerPack): Promise<string> {
  const validated = validateStandoffLayerPack(pack);
  const jsonBytes = new TextEncoder().encode(JSON.stringify(validated));
  if (jsonBytes.byteLength > MAX_DECOMPRESSED_LAYER_BYTES) {
    throw new Error(
      `Standoff layer JSON (${String(jsonBytes.byteLength)} bytes) exceeds ${String(MAX_DECOMPRESSED_LAYER_BYTES)}-byte cap`,
    );
  }

  const { Compression } = getStreamCtors();
  const compressed = await runTransformStream(
    new Compression("gzip"),
    jsonBytes,
    MAX_DECOMPRESSED_LAYER_BYTES,
  );
  const token = encodeBase64Url(compressed);
  if (token.length > MAX_ENCODED_LAYER_CHARS) {
    throw new Error(
      `Compressed standoff layer (${String(token.length)} chars) exceeds ${String(MAX_ENCODED_LAYER_CHARS)}-char URL hash cap`,
    );
  }
  return `${LAYER_HASH_PREFIX}${token}`;
}

export type DecodeStandoffLayerResult =
  | { readonly ok: true; readonly pack: StandoffLayerPack }
  | { readonly ok: false; readonly error: string };

/**
 * Safely decode, gunzip (with streaming byte cap), and schema-validate a
 * `#layer=...` hash or full URL without throwing on malformed input.
 */
export async function decodeStandoffLayerFromHash(
  hashOrUrl: string,
): Promise<DecodeStandoffLayerResult> {
  const token = extractLayerTokenFromHash(hashOrUrl);
  if (token === null) {
    return { ok: false, error: "No #layer= parameter found" };
  }
  if (token.length > MAX_ENCODED_LAYER_CHARS) {
    return {
      ok: false,
      error: `Encoded #layer= exceeds ${String(MAX_ENCODED_LAYER_CHARS)}-character safety limit`,
    };
  }

  const compressed = decodeBase64Url(token);
  if (compressed === null || compressed.byteLength === 0) {
    return { ok: false, error: "Invalid base64url encoding in #layer=" };
  }

  try {
    const { Decompression } = getStreamCtors();
    const decompressed = await runTransformStream(
      new Decompression("gzip"),
      compressed,
      MAX_DECOMPRESSED_LAYER_BYTES,
    );
    const jsonText = new TextDecoder("utf-8", { fatal: true }).decode(decompressed);
    const parsed: unknown = JSON.parse(jsonText);
    const pack = validateStandoffLayerPack(parsed);
    return { ok: true, pack };
  } catch (err: unknown) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : "Failed to decode standoff layer",
    };
  }
}

/* --------------------------------------------------------------------------
   4. W3C TextQuoteSelector Builder & Nikud/Typo-Resilient Re-Anchoring
   -------------------------------------------------------------------------- */

/**
 * Build a W3C `TextQuoteSelector` from `[start, end)` character offsets in `text`
 * (compatible with either `source_raw` or `source_nikud`).
 */
export function createTextQuoteSelector(
  text: string,
  start: number,
  end: number,
  contextChars = 32,
): TextQuoteSelector | null {
  if (!text) return null;
  const s = Math.max(0, Math.min(text.length, Math.trunc(start)));
  const e = Math.max(s, Math.min(text.length, Math.trunc(end)));
  const exact = text.slice(s, e).trim();
  if (!exact || exact.length > MAX_SELECTOR_EXACT_CHARS) return null;

  // Adjust trimmed exact bounds so prefix/suffix sit flush against `exact`
  const leadTrim = text.slice(s, e).indexOf(exact);
  const actualStart = s + (leadTrim >= 0 ? leadTrim : 0);
  const actualEnd = actualStart + exact.length;

  const ctx = Math.max(0, Math.min(MAX_SELECTOR_CONTEXT_CHARS, Math.trunc(contextChars)));
  const prefix = ctx > 0 && actualStart > 0 ? text.slice(Math.max(0, actualStart - ctx), actualStart) : "";
  const suffix =
    ctx > 0 && actualEnd < text.length
      ? text.slice(actualEnd, Math.min(text.length, actualEnd + ctx))
      : "";

  return {
    type: "TextQuoteSelector",
    exact,
    ...(prefix ? { prefix } : {}),
    ...(suffix ? { suffix } : {}),
  };
}

export interface AnchoredTextQuoteMatch {
  readonly start: number;
  readonly end: number;
  readonly matchedText: string;
  readonly method: "exact" | "consonantal";
}

function commonSuffixScore(a: string, b: string): number {
  const limit = Math.min(a.length, b.length);
  let k = 0;
  while (k < limit && a[a.length - 1 - k] === b[b.length - 1 - k]) {
    k++;
  }
  return k;
}

function commonPrefixScore(a: string, b: string): number {
  const limit = Math.min(a.length, b.length);
  let k = 0;
  while (k < limit && a[k] === b[k]) {
    k++;
  }
  return k;
}

function isHebrewCombiningMarkCode(code: number): boolean {
  return (
    code >= 0x0591 &&
    code <= 0x05c7 &&
    code !== 0x05be &&
    code !== 0x05c0 &&
    code !== 0x05c3 &&
    code !== 0x05c6
  );
}

interface NormalizedConsonantMap {
  readonly norm: string;
  readonly origStart: readonly number[];
  readonly origEnd: readonly number[];
}

function buildConsonantAnchorMap(text: string): NormalizedConsonantMap {
  let norm = "";
  const origStart: number[] = [];
  const origEnd: number[] = [];
  let prevSpace = true;

  for (let i = 0; i < text.length; i++) {
    const ch = text[i] ?? "";
    const code = ch.charCodeAt(0);
    if (isHebrewCombiningMarkCode(code)) {
      if (!prevSpace && origEnd.length > 0) {
        origEnd[origEnd.length - 1] = i + 1;
      }
      continue;
    }

    const stripped = foldFinalHebrewLetters(normalizeHebrewQuotes(stripHebrewDiacritics(ch)));
    if (/[\u05D0-\u05EAA-Za-z0-9]/.test(stripped)) {
      let endIdx = i + 1;
      while (endIdx < text.length && isHebrewCombiningMarkCode(text.charCodeAt(endIdx))) {
        endIdx++;
      }
      norm += stripped.toLowerCase();
      origStart.push(i);
      origEnd.push(endIdx);
      prevSpace = false;
    } else if (/[\s\u05BE\u05C0\u05C3\-\u2013\u2014]/.test(ch)) {
      if (!prevSpace) {
        norm += " ";
        origStart.push(i);
        origEnd.push(i + 1);
        prevSpace = true;
      }
    }
  }

  if (norm.endsWith(" ")) {
    norm = norm.slice(0, -1);
    origStart.pop();
    origEnd.pop();
  }

  return { norm, origStart, origEnd };
}

/**
 * Re-anchor a W3C `TextQuoteSelector` onto `targetText` (whether pointed with
 * nikud, unpointed `source_raw`, or punctuated), disambiguating duplicate phrases
 * using `prefix` and `suffix` context.
 */
export function anchorTextQuoteSelector(
  targetText: string,
  selector: TextQuoteSelector,
): AnchoredTextQuoteMatch | null {
  if (!targetText || !selector.exact) return null;

  const pref = selector.prefix ?? "";
  const suf = selector.suffix ?? "";

  // Pass 1: Fast literal substring match
  const exactHits: number[] = [];
  let searchFrom = 0;
  while (searchFrom <= targetText.length - selector.exact.length) {
    const idx = targetText.indexOf(selector.exact, searchFrom);
    if (idx < 0) break;
    exactHits.push(idx);
    searchFrom = idx + 1;
  }

  if (exactHits.length > 0) {
    let bestStart = exactHits[0] ?? 0;
    let bestScore = -1;
    for (const pos of exactHits) {
      let endPos = pos + selector.exact.length;
      while (endPos < targetText.length && isHebrewCombiningMarkCode(targetText.charCodeAt(endPos))) {
        endPos++;
      }
      const leftCtx = targetText.slice(Math.max(0, pos - pref.length - 8), pos);
      const rightCtx = targetText.slice(endPos, Math.min(targetText.length, endPos + suf.length + 8));
      const score = commonSuffixScore(leftCtx, pref) + commonPrefixScore(rightCtx, suf);
      if (score > bestScore) {
        bestScore = score;
        bestStart = pos;
      }
    }
    let bestEnd = bestStart + selector.exact.length;
    while (bestEnd < targetText.length && isHebrewCombiningMarkCode(targetText.charCodeAt(bestEnd))) {
      bestEnd++;
    }
    return {
      start: bestStart,
      end: bestEnd,
      matchedText: targetText.slice(bestStart, bestEnd),
      method: "exact",
    };
  }

  // Pass 2: Consonantal nikud/maqaf/punctuation-insensitive match
  const targetMap = buildConsonantAnchorMap(targetText);
  const exactMap = buildConsonantAnchorMap(selector.exact);
  if (!targetMap.norm || !exactMap.norm) return null;

  const normHits: number[] = [];
  let nPos = 0;
  while (nPos <= targetMap.norm.length - exactMap.norm.length) {
    const idx = targetMap.norm.indexOf(exactMap.norm, nPos);
    if (idx < 0) break;
    normHits.push(idx);
    nPos = idx + 1;
  }

  if (normHits.length === 0) return null;

  const normPref = buildConsonantAnchorMap(pref).norm;
  const normSuf = buildConsonantAnchorMap(suf).norm;

  let bestNormIdx = normHits[0] ?? 0;
  let bestNormScore = -1;
  for (const hitIdx of normHits) {
    const hitEnd = hitIdx + exactMap.norm.length;
    const leftNorm = targetMap.norm
      .slice(Math.max(0, hitIdx - normPref.length - 8), hitIdx)
      .trimEnd();
    const rightNorm = targetMap.norm
      .slice(hitEnd, Math.min(targetMap.norm.length, hitEnd + normSuf.length + 8))
      .trimStart();
    const score = commonSuffixScore(leftNorm, normPref) + commonPrefixScore(rightNorm, normSuf);
    if (score > bestNormScore) {
      bestNormScore = score;
      bestNormIdx = hitIdx;
    }
  }

  const origStart = targetMap.origStart[bestNormIdx];
  const origEnd = targetMap.origEnd[bestNormIdx + exactMap.norm.length - 1];
  if (origStart === undefined || origEnd === undefined || origEnd <= origStart) {
    return null;
  }

  return {
    start: origStart,
    end: origEnd,
    matchedText: targetText.slice(origStart, origEnd),
    method: "consonantal",
  };
}
