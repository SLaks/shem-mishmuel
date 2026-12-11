import type { ReactNode } from "react";
import { normalizeDiyukSpan, normalizeExcerptSpans } from "../../../citation-highlight.js";

export interface HighlightedExcerptProps {
  readonly text: string | null | undefined;
  readonly quoteSpans?: unknown;
  readonly diyukSpan?: unknown;
  readonly maxLen?: number;
}

export function HighlightedExcerpt({
  text,
  quoteSpans,
  diyukSpan,
  maxLen,
}: HighlightedExcerptProps): ReactNode {
  const full = text ?? "";
  if (full === "") return null;

  const fullQList = normalizeExcerptSpans(quoteSpans, full.length);
  const fullDSpan = normalizeDiyukSpan(diyukSpan, full.length);

  let raw = full;
  let qList = fullQList;
  let dSpan = fullDSpan;

  if (maxLen !== undefined && maxLen > 0 && full.length > maxLen) {
    const focus = fullQList[0] ?? fullDSpan;
    if (focus === null) {
      let cut = full.lastIndexOf(" ", maxLen);
      if (cut < maxLen * 0.45) cut = maxLen;
      raw = `${full.slice(0, cut).trimEnd()}…`;
      qList = [];
      dSpan = null;
    } else {
      const center = Math.floor((focus.start + focus.end) / 2);
      let winStart = Math.max(0, center - Math.floor(maxLen / 2));
      let winEnd = Math.min(full.length, winStart + maxLen);
      if (winEnd - winStart < maxLen) {
        winStart = Math.max(0, winEnd - maxLen);
      }
      if (winStart > 0) {
        const ws = full.indexOf(" ", winStart);
        if (ws >= 0 && ws < focus.start && winEnd - ws > 40) {
          winStart = ws + 1;
        }
      }
      if (winEnd < full.length) {
        const we = full.lastIndexOf(" ", winEnd);
        if (we > focus.end && we - winStart > 40) {
          winEnd = we;
        }
      }
      const lead = winStart > 0 ? "…" : "";
      const trail = winEnd < full.length ? "…" : "";
      const offset = lead.length - winStart;
      const sliced = full.slice(winStart, winEnd);
      raw = `${lead}${sliced}${trail}`;
      qList = fullQList
        .map((s) => ({
          start: Math.max(winStart, s.start) + offset,
          end: Math.min(winEnd, s.end) + offset,
        }))
        .filter((s) => s.end > s.start);
      dSpan =
        fullDSpan !== null &&
        fullDSpan.end > winStart &&
        fullDSpan.start < winEnd
          ? {
              start: Math.max(winStart, fullDSpan.start) + offset,
              end: Math.min(winEnd, fullDSpan.end) + offset,
            }
          : null;
    }
  }

  if (qList.length === 0 && dSpan === null) {
    return raw;
  }

  const bounds = new Set<number>([0, raw.length]);
  for (const s of qList) {
    bounds.add(s.start);
    bounds.add(s.end);
  }
  if (dSpan) {
    bounds.add(dSpan.start);
    bounds.add(dSpan.end);
  }

  const sorted = Array.from(bounds).sort((a, b) => a - b);
  const parts: ReactNode[] = [];

  for (let i = 0; i < sorted.length - 1; i++) {
    const a = sorted[i];
    const b = sorted[i + 1];
    if (a === undefined || b === undefined || a >= b) continue;
    const mid = (a + b) / 2;
    const inQ = qList.some((s) => mid >= s.start && mid <= s.end);
    const inD = dSpan !== null && mid >= dSpan.start && mid <= dSpan.end;
    const slice = raw.slice(a, b);
    const key = `${String(a)}-${String(b)}`;

    if (inQ && inD) {
      parts.push(
        <mark key={key} className="cit-quote-mark diyuk-mark">
          {slice}
        </mark>,
      );
    } else if (inQ) {
      parts.push(
        <mark key={key} className="cit-quote-mark">
          {slice}
        </mark>,
      );
    } else if (inD) {
      parts.push(
        <mark key={key} className="diyuk-mark">
          {slice}
        </mark>,
      );
    } else {
      parts.push(slice);
    }
  }

  return <>{parts}</>;
}
