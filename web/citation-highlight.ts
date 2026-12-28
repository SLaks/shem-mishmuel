/**
 * Pure client-side normalizer and run partitioner for precomputed quoted-phrase
 * (`quote_spans`) and verbal-diyuk (`diyuk_span`) citation excerpt highlights.
 *
 * Span inputs are typed as `unknown` on purpose: they come straight from
 * corpus JSON (`quote_spans`, `diyuk_check.diyuk_span`) and are validated,
 * clamped, and normalized at runtime.
 */

/** A normalized, half-open `[start, end)` character span. */
export interface ExcerptSpan {
  start: number;
  end: number;
}

/** Contiguous formatted slice within a highlighted citation excerpt. */
export interface ExcerptHighlightRun {
  readonly text: string;
  readonly isQuote: boolean;
  readonly isDiyuk: boolean;
}

export interface HighlightOptions {
  /** Raw `[start, end]` tuples or `{ start, end }` objects. */
  readonly quoteSpans?: unknown;
  /** Raw `[start, end]` tuple or `{ start, end }` object. */
  readonly diyukSpan?: unknown;
}

function parseSpanPair(raw: unknown, maxLen: number): ExcerptSpan | null {
  if (raw === null || raw === undefined || !Number.isFinite(maxLen) || maxLen <= 0) {
    return null;
  }
  let start: unknown;
  let end: unknown;
  if (Array.isArray(raw) && raw.length === 2) {
    start = raw[0];
    end = raw[1];
  } else if (typeof raw === "object") {
    const obj = raw as { readonly start?: unknown; readonly end?: unknown };
    start = obj.start;
    end = obj.end;
  } else {
    return null;
  }
  if (typeof start !== "number" || typeof end !== "number" || !Number.isInteger(start) || !Number.isInteger(end)) {
    return null;
  }
  const clampedStart = Math.max(0, Math.min(maxLen, start));
  const clampedEnd = Math.max(0, Math.min(maxLen, end));
  return clampedStart < clampedEnd ? { start: clampedStart, end: clampedEnd } : null;
}

/**
 * Normalize an array of precomputed `[start, end]` or `{ start, end }` spans
 * into sorted, non-overlapping `{ start, end }` objects clamped to `[0, maxLen]`.
 */
export function normalizeExcerptSpans(rawSpans: unknown, maxLen: number): ExcerptSpan[] {
  if (!Array.isArray(rawSpans) || rawSpans.length === 0 || !Number.isFinite(maxLen) || maxLen <= 0) {
    return [];
  }
  const parsed: ExcerptSpan[] = [];
  for (const item of rawSpans) {
    const span = parseSpanPair(item, maxLen);
    if (span !== null) {
      parsed.push(span);
    }
  }
  parsed.sort((a, b) => {
    const cmp = a.start - b.start;
    return cmp !== 0 ? cmp : a.end - b.end;
  });

  const nonOverlapping: ExcerptSpan[] = [];
  let prevEnd = 0;
  for (const sp of parsed) {
    if (sp.start >= prevEnd) {
      nonOverlapping.push({ start: sp.start, end: sp.end });
      prevEnd = sp.end;
    } else if (sp.end > prevEnd && nonOverlapping.length > 0) {
      const last = nonOverlapping[nonOverlapping.length - 1];
      if (last !== undefined) {
        last.end = sp.end;
      }
      prevEnd = sp.end;
    }
  }
  return nonOverlapping;
}

/**
 * Normalize a precomputed `[start, end]` or `{ start, end }` diyuk span.
 */
export function normalizeDiyukSpan(rawSpan: unknown, maxLen: number): ExcerptSpan | null {
  return parseSpanPair(rawSpan, maxLen);
}

function partitionHighlightRuns(
  text: string,
  quoteSpans: unknown,
  diyukSpan: unknown,
): ExcerptHighlightRun[] {
  if (!text) return [];

  const qList = normalizeExcerptSpans(quoteSpans, text.length);
  const dSpan = normalizeDiyukSpan(diyukSpan, text.length);
  if (qList.length === 0 && dSpan === null) {
    return [{ text, isQuote: false, isDiyuk: false }];
  }

  const bounds = new Set<number>([0, text.length]);
  for (const s of qList) {
    bounds.add(s.start);
    bounds.add(s.end);
  }
  if (dSpan !== null) {
    bounds.add(dSpan.start);
    bounds.add(dSpan.end);
  }

  const sorted = Array.from(bounds).sort((a, b) => a - b);
  const runs: ExcerptHighlightRun[] = [];
  for (let i = 0; i < sorted.length - 1; i++) {
    const a = sorted[i];
    const b = sorted[i + 1];
    if (a === undefined || b === undefined || a >= b) continue;
    const mid = (a + b) / 2;
    const isQuote = qList.some((s) => mid >= s.start && mid <= s.end);
    const isDiyuk = dSpan !== null && mid >= dSpan.start && mid <= dSpan.end;
    runs.push({ text: text.slice(a, b), isQuote, isDiyuk });
  }
  return runs;
}

/**
 * Partition `rawExcerpt` into contiguous runs with `isQuote` and `isDiyuk` flags.
 */
export function buildExcerptHighlightRuns(
  rawExcerpt: string | null | undefined,
  options?: HighlightOptions | null,
): ExcerptHighlightRun[] {
  if (!rawExcerpt) return [];
  const opts = options ?? {};
  return partitionHighlightRuns(rawExcerpt, opts.quoteSpans, opts.diyukSpan);
}

/**
 * Build centered hover-preview runs wrapped at `maxChars` around the first precomputed
 * highlight span when `rawExcerpt` exceeds `maxChars`.
 */
export function buildCenteredExcerptPreviewRuns(
  rawExcerpt: string | null | undefined,
  options?: HighlightOptions | null,
  maxChars = 200,
): ExcerptHighlightRun[] {
  if (!rawExcerpt) return [];
  const opts = options ?? {};
  const quoteSpans = normalizeExcerptSpans(opts.quoteSpans, rawExcerpt.length);
  const diyukSpan = normalizeDiyukSpan(opts.diyukSpan, rawExcerpt.length);

  if (!Number.isFinite(maxChars) || maxChars <= 0 || rawExcerpt.length <= maxChars) {
    return partitionHighlightRuns(rawExcerpt, quoteSpans, diyukSpan);
  }

  const focus = quoteSpans[0] ?? diyukSpan;
  if (focus === null) {
    const sp = rawExcerpt.lastIndexOf(" ", maxChars);
    const cut = sp >= maxChars * 0.55 ? sp : maxChars;
    const slice = rawExcerpt.slice(0, cut);
    const suffix = /(?:\u2026|\.{3})$/.test(slice) ? "" : "…";
    return [{ text: `${slice}${suffix}`, isQuote: false, isDiyuk: false }];
  }

  const lead = Math.min(48, Math.max(20, Math.floor((maxChars - (focus.end - focus.start)) / 2)));
  let winStart = Math.max(0, focus.start - lead);
  if (winStart > 0) {
    const nextSp = rawExcerpt.indexOf(" ", winStart);
    if (nextSp !== -1 && nextSp + 1 <= focus.start) {
      winStart = nextSp + 1;
    }
  }
  let winEnd = Math.min(rawExcerpt.length, winStart + maxChars);
  if (winEnd < rawExcerpt.length) {
    const prevSp = rawExcerpt.lastIndexOf(" ", winEnd);
    if (prevSp >= Math.min(focus.end, winStart + maxChars - 10) && prevSp > winStart + 80) {
      winEnd = prevSp;
    }
  }

  const slice = rawExcerpt.slice(winStart, winEnd);
  const clipSpan = (s: ExcerptSpan | null): ExcerptSpan | null => {
    if (s === null || s.end <= winStart || s.start >= winEnd) return null;
    const cs = Math.max(0, s.start - winStart);
    const ce = Math.min(slice.length, s.end - winStart);
    return ce > cs ? { start: cs, end: ce } : null;
  };
  const winQuotes: ExcerptSpan[] = [];
  for (const qs of quoteSpans) {
    const clipped = clipSpan(qs);
    if (clipped !== null) {
      winQuotes.push(clipped);
    }
  }
  const winDiyuk = clipSpan(diyukSpan);

  const runs = partitionHighlightRuns(slice, winQuotes, winDiyuk);
  const prefix = winStart > 0 && !/^(?:\u2026|\.{3})/.test(slice) ? "…" : "";
  const suffix = winEnd < rawExcerpt.length && !/(?:\u2026|\.{3})$/.test(slice) ? "…" : "";

  if (prefix) {
    const first = runs[0];
    if (first !== undefined && !first.isQuote && !first.isDiyuk) {
      runs[0] = { text: `${prefix}${first.text}`, isQuote: false, isDiyuk: false };
    } else {
      runs.unshift({ text: prefix, isQuote: false, isDiyuk: false });
    }
  }
  if (suffix) {
    const last = runs[runs.length - 1];
    if (last !== undefined && !last.isQuote && !last.isDiyuk) {
      runs[runs.length - 1] = { text: `${last.text}${suffix}`, isQuote: false, isDiyuk: false };
    } else {
      runs.push({ text: suffix, isQuote: false, isDiyuk: false });
    }
  }
  return runs;
}

/** Concatenate the plain text of all runs returned by `buildExcerptHighlightRuns`. */
export function joinExcerptHighlightRuns(runs: readonly ExcerptHighlightRun[]): string {
  return runs.map((r) => r.text).join("");
}
