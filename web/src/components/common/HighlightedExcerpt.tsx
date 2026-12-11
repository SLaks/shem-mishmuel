import type { ReactNode } from "react";
import { normalizeDiyukSpan, normalizeExcerptSpans } from "../../../citation-highlight.js";

export interface HighlightedExcerptProps {
  readonly text: string | null | undefined;
  readonly quoteSpans?: unknown;
  readonly diyukSpan?: unknown;
}

export function HighlightedExcerpt({
  text,
  quoteSpans,
  diyukSpan,
}: HighlightedExcerptProps): ReactNode {
  const raw = text ?? "";
  if (!raw) return null;

  const qList = normalizeExcerptSpans(quoteSpans, raw.length);
  const dSpan = normalizeDiyukSpan(diyukSpan, raw.length);
  if (qList.length === 0 && !dSpan) {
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
