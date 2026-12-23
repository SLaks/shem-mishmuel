import { memo, type ReactNode } from "react";
import {
  buildCenteredExcerptPreviewRuns,
  buildExcerptHighlightRuns,
} from "../../../citation-highlight.ts";

export interface HighlightedExcerptProps {
  readonly text: string | null | undefined;
  readonly quoteSpans?: unknown;
  readonly diyukSpan?: unknown;
  readonly maxLen?: number;
}

export const HighlightedExcerpt = memo(function HighlightedExcerpt({
  text,
  quoteSpans,
  diyukSpan,
  maxLen,
}: HighlightedExcerptProps): ReactNode {
  const runs =
    maxLen !== undefined && maxLen > 0
      ? buildCenteredExcerptPreviewRuns(text, { quoteSpans, diyukSpan }, maxLen)
      : buildExcerptHighlightRuns(text, { quoteSpans, diyukSpan });

  if (runs.length === 0) return null;
  if (runs.length === 1 && runs[0] !== undefined && !runs[0].isQuote && !runs[0].isDiyuk) {
    return runs[0].text;
  }

  return (
    <>
      {runs.map((run, idx) => {
        const key = `${String(run.isQuote)}-${String(run.isDiyuk)}-${run.text.slice(0, 12)}-${String(idx)}`;
        if (run.isQuote && run.isDiyuk) {
          return (
            <mark key={key} className="cit-quote-mark diyuk-mark">
              {run.text}
            </mark>
          );
        }
        if (run.isQuote) {
          return (
            <mark key={key} className="cit-quote-mark">
              {run.text}
            </mark>
          );
        }
        if (run.isDiyuk) {
          return (
            <mark key={key} className="diyuk-mark">
              {run.text}
            </mark>
          );
        }
        return run.text;
      })}
    </>
  );
});
