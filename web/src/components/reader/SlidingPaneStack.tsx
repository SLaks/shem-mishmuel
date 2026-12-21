import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { CloseIcon, CollapsePanelIcon, ExternalLinkIcon, InSeferIcon, ParallelsIcon } from "../common/Icons.tsx";

export const SlidingPaneStack = memo(function SlidingPaneStack(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const pinnedPanes = useAppSelector((s) => s.pinnedPanes);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  if (pinnedPanes.length === 0) return null;

  return (
    <aside
      id="sliding-pane-stack"
      className="sliding-pane-stack no-print"
      aria-label={dict.studyDeskAria}
      dir="rtl"
    >
      {pinnedPanes.map((pane) => {
        const extUrl = safeHttpUrl(pane.externalUrl);
        if (pane.collapsed) {
          return (
            <div key={pane.id} className="sliding-pane is-collapsed">
              <button
                type="button"
                className="sliding-pane-spine-btn"
                title={dict.expandPaneBtn}
                aria-label={`${dict.expandPaneBtn}: ${pane.titleHe}`}
                onClick={() => actions.toggleCollapseStudyPane?.(pane.id)}
              >
                <span className="spine-title" dir="rtl">
                  {pane.titleHe}
                </span>
              </button>
            </div>
          );
        }

        return (
          <article key={pane.id} className="sliding-pane" dir={dir}>
            <header className="sliding-pane-header" dir={dir}>
              <div className="sliding-pane-titles">
                <h4 dir="rtl">{pane.titleHe}</h4>
                {pane.subMetaHe !== "" && (
                  <span className="sliding-pane-meta" dir="rtl">
                    {pane.subMetaHe}
                  </span>
                )}
              </div>
              <div className="sliding-pane-btns">
                <button
                  type="button"
                  className="seg-tool-btn"
                  title={dict.collapsePaneBtn}
                  aria-label={dict.collapsePaneBtn}
                  onClick={() => actions.toggleCollapseStudyPane?.(pane.id)}
                >
                  <CollapsePanelIcon size={14} />
                </button>
                <button
                  type="button"
                  className="seg-tool-btn"
                  title={dict.unpinPopinBtn}
                  aria-label={dict.unpinPopinBtn}
                  onClick={() => actions.unpinStudyPane?.(pane.id)}
                >
                  <CloseIcon size={13} />
                </button>
              </div>
            </header>

            <div className="sliding-pane-body" dir="rtl">
              <div className="sliding-pane-excerpt">{pane.excerptHe}</div>
              {pane.noteHe !== undefined && pane.noteHe !== "" && (
                <div className="sliding-pane-note">{pane.noteHe}</div>
              )}
              {(pane.parallelLinks?.length ?? 0) > 0 && (
                <details className="sliding-pane-links-group" dir={dir}>
                  <summary>
                    <ParallelsIcon size={12} />
                    <span>{dict.slipTabParallels(pane.parallelLinks?.length ?? 0)}</span>
                  </summary>
                  <ul className="sliding-pane-links-list">
                    {(pane.parallelLinks ?? []).map((lk) => (
                      <li key={lk.id}>
                        <a className="sliding-pane-link" href={lk.href} dir="rtl">
                          <span>{lk.labelHe}</span>
                          {lk.metaText !== undefined && lk.metaText !== "" && (
                            <span className="sliding-pane-link-meta" dir={dir}>
                              {lk.metaText}
                            </span>
                          )}
                        </a>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              {(pane.inSeferLinks?.length ?? 0) > 0 && (
                <details className="sliding-pane-links-group" dir={dir}>
                  <summary>
                    <InSeferIcon size={12} />
                    <span>{dict.slipTabInSefer(pane.inSeferLinks?.length ?? 0)}</span>
                  </summary>
                  <ul className="sliding-pane-links-list">
                    {(pane.inSeferLinks ?? []).map((lk) => (
                      <li key={lk.id}>
                        <a className="sliding-pane-link" href={lk.href} dir="rtl">
                          <span>{lk.labelHe}</span>
                          {lk.metaText !== undefined && lk.metaText !== "" && (
                            <span className="sliding-pane-link-meta" dir={dir}>
                              {lk.metaText}
                            </span>
                          )}
                        </a>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </div>

            {(pane.internalHref !== undefined && pane.internalHref !== "") ||
            extUrl !== "" ? (
              <footer className="sliding-pane-footer" dir={dir}>
                {pane.internalHref !== undefined && pane.internalHref !== "" && (
                  <a className="subtle-btn" href={pane.internalHref} dir={dir}>
                    {dict.openInternalMaamar}
                  </a>
                )}
                {extUrl !== "" && (
                  <a
                    className="subtle-btn"
                    href={extUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    dir={dir}
                  >
                    <span>{dict.slipOpenSefariaShort}</span>
                    <ExternalLinkIcon size={12} />
                  </a>
                )}
              </footer>
            ) : null}
          </article>
        );
      })}
    </aside>
  );
});
