/**
 * Pure client-side normalizer and run partitioner for precomputed quoted-phrase
 * (`quote_spans`) and verbal-diyuk (`diyuk_span`) citation excerpt highlights.
 */

function parseSpanPair(raw, maxLen) {
  if (!raw || !Number.isFinite(maxLen) || maxLen <= 0) return null;
  let start;
  let end;
  if (Array.isArray(raw) && raw.length === 2) {
    start = raw[0];
    end = raw[1];
  } else if (typeof raw === "object") {
    start = raw.start;
    end = raw.end;
  } else {
    return null;
  }
  if (!Number.isInteger(start) || !Number.isInteger(end)) return null;
  const clampedStart = Math.max(0, Math.min(maxLen, start));
  const clampedEnd = Math.max(0, Math.min(maxLen, end));
  return clampedStart < clampedEnd ? { start: clampedStart, end: clampedEnd } : null;
}

/**
 * Normalize an array of precomputed `[start, end]` or `{ start, end }` spans
 * into sorted, non-overlapping `{ start, end }` objects clamped to `[0, maxLen]`.
 */
export function normalizeExcerptSpans(rawSpans, maxLen) {
  if (!Array.isArray(rawSpans) || !rawSpans.length || !Number.isFinite(maxLen) || maxLen <= 0) {
    return [];
  }
  const parsed = rawSpans
    .map((item) => parseSpanPair(item, maxLen))
    .filter(Boolean)
    .sort((a, b) => a.start - b.start || a.end - b.end);

  const nonOverlapping = [];
  let prevEnd = 0;
  for (const sp of parsed) {
    if (sp.start >= prevEnd) {
      nonOverlapping.push({ start: sp.start, end: sp.end });
      prevEnd = sp.end;
    } else if (sp.end > prevEnd && nonOverlapping.length > 0) {
      const last = nonOverlapping[nonOverlapping.length - 1];
      last.end = sp.end;
      prevEnd = sp.end;
    }
  }
  return nonOverlapping;
}

/**
 * Normalize a precomputed `[start, end]` or `{ start, end }` diyuk span.
 */
export function normalizeDiyukSpan(rawSpan, maxLen) {
  return parseSpanPair(rawSpan, maxLen);
}

function partitionHighlightRuns(text, quoteSpans, diyukSpan) {
  if (!text) return [];

  const qList = normalizeExcerptSpans(quoteSpans, text.length);
  const dSpan = normalizeDiyukSpan(diyukSpan, text.length);
  if (!qList.length && !dSpan) {
    return [{ text, isQuote: false, isDiyuk: false }];
  }

  const bounds = new Set([0, text.length]);
  for (const s of qList) {
    bounds.add(s.start);
    bounds.add(s.end);
  }
  if (dSpan) {
    bounds.add(dSpan.start);
    bounds.add(dSpan.end);
  }

  const sorted = Array.from(bounds).sort((a, b) => a - b);
  const runs = [];
  for (let i = 0; i < sorted.length - 1; i++) {
    const a = sorted[i];
    const b = sorted[i + 1];
    if (a >= b) continue;
    const mid = (a + b) / 2;
    const isQuote = qList.some((s) => mid >= s.start && mid <= s.end);
    const isDiyuk = Boolean(dSpan && mid >= dSpan.start && mid <= dSpan.end);
    runs.push({ text: text.slice(a, b), isQuote, isDiyuk });
  }
  return runs;
}

/**
 * Partition `rawExcerpt` into contiguous runs with `isQuote` and `isDiyuk` flags.
 */
export function buildExcerptHighlightRuns(rawExcerpt, options = {}) {
  if (!rawExcerpt) return [];
  const opts = options || {};
  return partitionHighlightRuns(rawExcerpt, opts.quoteSpans, opts.diyukSpan);
}

/**
 * Build centered hover-preview runs wrapped at `maxChars` around the first precomputed
 * highlight span when `rawExcerpt` exceeds `maxChars`.
 */
export function buildCenteredExcerptPreviewRuns(
  rawExcerpt,
  options = {},
  maxChars = 200
) {
  if (!rawExcerpt) return [];
  const opts = options || {};
  const quoteSpans = normalizeExcerptSpans(opts.quoteSpans, rawExcerpt.length);
  const diyukSpan = normalizeDiyukSpan(opts.diyukSpan, rawExcerpt.length);

  if (!Number.isFinite(maxChars) || maxChars <= 0 || rawExcerpt.length <= maxChars) {
    return partitionHighlightRuns(rawExcerpt, quoteSpans, diyukSpan);
  }

  const focus = quoteSpans[0] || diyukSpan;
  if (!focus) {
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
  const clipSpan = (s) => {
    if (!s || s.end <= winStart || s.start >= winEnd) return null;
    const cs = Math.max(0, s.start - winStart);
    const ce = Math.min(slice.length, s.end - winStart);
    return ce > cs ? { start: cs, end: ce } : null;
  };
  const winQuotes = quoteSpans.map(clipSpan).filter(Boolean);
  const winDiyuk = clipSpan(diyukSpan);

  const runs = partitionHighlightRuns(slice, winQuotes, winDiyuk);
  const prefix = winStart > 0 && !/^(?:\u2026|\.{3})/.test(slice) ? "…" : "";
  const suffix = winEnd < rawExcerpt.length && !/(?:\u2026|\.{3})$/.test(slice) ? "…" : "";

  if (prefix) {
    const first = runs[0];
    if (first && !first.isQuote && !first.isDiyuk) {
      runs[0] = { text: `${prefix}${first.text}`, isQuote: false, isDiyuk: false };
    } else {
      runs.unshift({ text: prefix, isQuote: false, isDiyuk: false });
    }
  }
  if (suffix) {
    const last = runs[runs.length - 1];
    if (last && !last.isQuote && !last.isDiyuk) {
      runs[runs.length - 1] = { text: `${last.text}${suffix}`, isQuote: false, isDiyuk: false };
    } else {
      runs.push({ text: suffix, isQuote: false, isDiyuk: false });
    }
  }
  return runs;
}

// Thin HTML adapters retained solely for the untracked `demos.html` Rollup entry (`web/demos/makor-renderer.js`);
// deliberately omitted from `citation-highlight.d.ts` so strict TS production code and tests use structured runs.
function defaultHtmlEsc(str) {
  return String(str ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function runsToHtml(runs, escFn) {
  const esc = typeof escFn === "function" ? escFn : defaultHtmlEsc;
  return runs.map((r) => {
    const s = esc(r.text);
    if (r.isQuote && r.isDiyuk) return `<mark class="cit-quote-mark diyuk-mark">${s}</mark>`;
    if (r.isQuote) return `<mark class="cit-quote-mark">${s}</mark>`;
    return r.isDiyuk ? `<mark class="diyuk-mark">${s}</mark>` : s;
  }).join("");
}

export function highlightCitationExcerpt(rawExcerpt, options = {}, escFn = defaultHtmlEsc) {
  return runsToHtml(buildExcerptHighlightRuns(rawExcerpt, options), escFn);
}

export function buildCenteredExcerptPreview(rawExcerpt, options = {}, escFn = defaultHtmlEsc, maxChars = 200) {
  return runsToHtml(buildCenteredExcerptPreviewRuns(rawExcerpt, options, maxChars), escFn);
}
