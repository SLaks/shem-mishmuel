import { memo, type ReactNode } from "react";
import {
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions } from "../../state/appBridge.ts";
import type { GraphTrailStop, TocEntry, UiLang } from "../../types/corpus.ts";
import { handleMaamarChipClick } from "../common/chipPopupHandlers.ts";

export interface ConnectedBacklinkItem {
  readonly maamarId: string;
  readonly segIndex: number | null;
  readonly relationHe: string;
  readonly relationEn: string;
  readonly snippetHe?: string;
}

export interface BacklinksFooterProps {
  readonly currentMaamarTitleHe: string;
  readonly items: readonly ConnectedBacklinkItem[];
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly uiLang: UiLang;
}

export const BacklinksFooter = memo(function BacklinksFooter({
  currentMaamarTitleHe,
  items,
  tocById,
  uiLang,
}: BacklinksFooterProps): ReactNode {
  if (items.length === 0) return null;

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const actions = getAppBridgeActions();

  const seenStopIds = new Set<string>();
  const trailStops: GraphTrailStop[] = [];
  for (const it of items) {
    const te = tocById[it.maamarId];
    if (te === undefined || seenStopIds.has(it.maamarId)) continue;
    seenStopIds.add(it.maamarId);
    trailStops.push({
      maamarId: it.maamarId,
      segIndex: it.segIndex,
      labelHe: te.header_he || it.maamarId,
      edgeLabelHe: it.relationHe,
    });
    if (trailStops.length >= 8) break;
  }

  const handleStartTrail = (): void => {
    if (trailStops.length < 2) return;
    actions.startGraphTrail?.({
      titleHe: currentMaamarTitleHe,
      stops: trailStops,
      currentIndex: 0,
    });
  };

  return (
    <section
      className="backlinks-footer-box no-print"
      aria-label={dict.backlinksHeading(items.length)}
      dir={dir}
    >
      <details className="backlinks-accordion" open>
        <summary className="backlinks-summary" dir={dir}>
          <div>
            <strong>{dict.backlinksHeading(items.length)}</strong>
            <div className="backlinks-sub">{dict.backlinksSubtitle}</div>
          </div>
          {trailStops.length >= 2 && (
            <button
              type="button"
              className="subtle-btn"
              dir={dir}
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                handleStartTrail();
              }}
            >
              {dict.compassStartTrail}
            </button>
          )}
        </summary>

        <div className="locus-chips backlinks-chips">
          {items.map((item, idx) => {
            const te = tocById[item.maamarId];
            if (te === undefined) return null;
            const secLbl = sectionTitleUi(
              uiLang,
              te.section_id ?? "",
              te.section_title_he ?? "",
            );
            const yrLbl = yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric);
            const relLbl = uiLang === "en" ? item.relationEn : item.relationHe;
            const href =
              actions.buildMaamarUrl?.(item.maamarId, {
                seg: item.segIndex,
              }) ?? `/maamar/${encodeURIComponent(item.maamarId)}`;
            const chipMeta = `${secLbl} · ${yrLbl} · ${relLbl}`;
            return (
              <a
                key={`${item.maamarId}-${String(item.segIndex ?? 0)}-${String(idx)}`}
                className="locus-chip backlink-chip"
                href={href}
                aria-haspopup="dialog"
                onPointerEnter={() => actions.prefetchMaamar?.(item.maamarId)}
                onClick={(e) => {
                  handleMaamarChipClick(e, {
                    id: `backlink:${item.maamarId}:${String(item.segIndex ?? 0)}`,
                    maamarId: item.maamarId,
                    labelHe: te.header_he,
                    subLabelHe: chipMeta,
                    segIndex: item.segIndex,
                    href,
                    fragmentHe: item.snippetHe,
                  });
                }}
              >
                <div className="chip-meta-en" dir={dir}>
                  {chipMeta}
                </div>
                <div dir="rtl">{te.header_he}</div>
                {item.snippetHe !== undefined && item.snippetHe !== "" && (
                  <div className="text-muted-sm" dir="rtl">
                    {item.snippetHe}
                  </div>
                )}
              </a>
            );
          })}
        </div>
      </details>
    </section>
  );
});
