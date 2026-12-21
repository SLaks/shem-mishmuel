import type { MouseEvent } from "react";
import {
  openEntitySnippetPopup,
  type EntityExpounderContext,
} from "../../state/entityPopupStore.ts";

export function isPlainLeftClick(e: MouseEvent<HTMLElement>): boolean {
  return e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey;
}

export interface OpenMaamarChipOpts {
  readonly id: string;
  readonly maamarId: string;
  readonly labelHe: string;
  readonly subLabelHe?: string | undefined;
  readonly segIndex?: number | null | undefined;
  readonly href?: string | undefined;
  readonly fragmentHe?: string | undefined;
  readonly biurNoteHe?: string | undefined;
}

export function handleMaamarChipClick(
  e: MouseEvent<HTMLElement>,
  opts: OpenMaamarChipOpts,
): void {
  if (!isPlainLeftClick(e)) return;
  e.preventDefault();
  openEntitySnippetPopup(
    {
      id: opts.id,
      labelHe: opts.labelHe,
      subLabelHe: opts.subLabelHe,
      edgeKind: "verified",
      nodeKind: "Maamar",
      targetMaamarId: opts.maamarId,
      targetSegIndex: opts.segIndex ?? null,
      internalHref: opts.href,
      fragmentHe: opts.fragmentHe,
      biurNoteHe: opts.biurNoteHe,
    },
    e.currentTarget,
  );
}

export interface OpenSourceChipOpts {
  readonly id: string;
  readonly labelHe: string;
  readonly subLabelHe?: string | undefined;
  readonly authorNameHe?: string | undefined;
  readonly badgeLabel?: string | undefined;
  readonly sefariaRef?: string | undefined;
  readonly externalUrl?: string | undefined;
  readonly topicPageHref?: string | undefined;
  readonly provider?: string | undefined;
  readonly fragmentHe?: string | undefined;
  readonly biurNoteHe?: string | undefined;
  readonly isUnavailable?: boolean | undefined;
  readonly quoteSpans?: readonly (readonly [number, number])[] | undefined;
  readonly expounderContext?: EntityExpounderContext | undefined;
}

export function handleSourceChipClick(
  e: MouseEvent<HTMLElement>,
  opts: OpenSourceChipOpts,
): void {
  if (!isPlainLeftClick(e)) return;
  e.preventDefault();
  openEntitySnippetPopup(
    {
      id: opts.id,
      labelHe: opts.labelHe,
      subLabelHe: opts.subLabelHe,
      authorNameHe: opts.authorNameHe,
      edgeKind: "verified",
      badgeLabel: opts.badgeLabel,
      nodeKind: "CanonicalSource",
      sefariaRef: opts.sefariaRef,
      externalUrl: opts.externalUrl,
      topicPageHref: opts.topicPageHref,
      provider: opts.provider,
      fragmentHe: opts.fragmentHe,
      biurNoteHe: opts.biurNoteHe,
      isUnavailable: opts.isUnavailable,
      quoteSpans: opts.quoteSpans,
      expounderContext: opts.expounderContext,
    },
    e.currentTarget,
  );
}
