import { useRef, type ChangeEvent, type KeyboardEvent, type ReactNode, type SyntheticEvent } from "react";
import {
  addMistake,
  clearMistakes,
  exportMistakesJson,
  formatMistakesForPrompt,
  getMistakeCategoryLabel,
  getMistakeCount,
  getMistakes,
  importMistakesJson,
  MISTAKE_CATEGORIES,
  removeMistake,
  updateMistake,
  type MistakeCategoryId,
  type MistakeLocation,
  type MistakeRecord,
} from "../../../mistake-store.js";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import {
  bumpMistakeRevision,
  getAppBridgeActions,
  type MistakeDraft,
  useAppSelector,
} from "../../state/appBridge.ts";
import type { MistakeModalTab } from "../../types/corpus.ts";
import { CopyIcon, DownloadIcon, TrashIcon, UploadIcon } from "../common/Icons.tsx";

const MISTAKE_TARGET_LABELS_HE: Readonly<Record<string, string>> = {
  citation: "מראה מקום",
  parallel: "הקבלה ועיון",
  self_ref: "הפניה עצמית",
  selfref: "הפניה עצמית",
  rashei_tevos: "ראשי תיבות",
  gloss: "ביאור מונח",
  typo: "תיקון דפוס",
  segment: "פסקה בגוף המאמר",
  makor: "לשון המקור",
  mavo: "מבוא למאמר",
  biur: "ביאור צד",
  heara: "הערה",
  iyun: "עיון",
  slip: "חלונית מקור",
  drawer: "חלונית עיון",
  reader: "קורא הספר",
  topics: "מפתח נושאים",
  sources: "מפתח מקורות",
  themes: "חבורות",
};

function localizeMistakeToken(token: string, isEn: boolean): string {
  if (isEn) return token;
  return MISTAKE_TARGET_LABELS_HE[token] ?? token;
}

function buildMetaParts(loc: Partial<MistakeLocation>): string[] {
  const parts: string[] = [];
  if (loc.targetRef) parts.push(loc.targetRef);
  if (loc.targetId) parts.push(loc.targetId);
  if (
    loc.charStart !== null &&
    loc.charStart !== undefined &&
    loc.charEnd !== null &&
    loc.charEnd !== undefined
  ) {
    parts.push(`offset ${String(loc.charStart)}–${String(loc.charEnd)}`);
  }
  if (
    loc.rawCharStart !== null &&
    loc.rawCharStart !== undefined &&
    loc.rawCharEnd !== null &&
    loc.rawCharEnd !== undefined
  ) {
    parts.push(`raw ${String(loc.rawCharStart)}–${String(loc.rawCharEnd)}`);
  }
  if (
    loc.occurrenceIndex !== null &&
    loc.occurrenceIndex !== undefined &&
    loc.occurrenceIndex !== 0 &&
    loc.occurrenceTotal !== null &&
    loc.occurrenceTotal !== undefined &&
    loc.occurrenceTotal !== 0
  ) {
    parts.push(`#${String(loc.occurrenceIndex)}/${String(loc.occurrenceTotal)}`);
  }
  return parts;
}

export function MistakeModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const mistakeModalTab = useAppSelector((s) => s.mistakeModalTab);
  const mistakeFilterCategory = useAppSelector((s) => s.mistakeFilterCategory);
  const mistakeDraft = useAppSelector((s) => s.mistakeDraft);
  const mistakeConfirmClear = useAppSelector((s) => s.mistakeConfirmClear);
  useAppSelector((s) => s.mistakeRevision);

  const formRef = useRef<HTMLFormElement | null>(null);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";
  const actions = getAppBridgeActions();

  const allMistakes = getMistakes();

  const fallbackLocation = (): Partial<MistakeLocation> =>
    actions.buildCurrentMistakeLocation ? actions.buildCurrentMistakeLocation() : { view: "reader" };

  const activeDraft: MistakeDraft = mistakeDraft ?? {
    editingId: null,
    category: "nikud",
    selectedText: "",
    context: "",
    location: fallbackLocation(),
  };

  const isEditing = Boolean(activeDraft.editingId);
  const tabs: readonly (readonly [MistakeModalTab, string])[] = [
    ["report", isEditing ? dict.mistakesTabEdit : dict.mistakesTabReport],
    ["queue", `${dict.mistakesTabQueue} (${String(allMistakes.length)})`],
  ];

  const resetDraft = (): void => {
    actions.setMistakeDraft?.({
      editingId: null,
      category: "nikud",
      selectedText: "",
      context: "",
      location: fallbackLocation(),
    });
  };

  const handleSubmit = (e: SyntheticEvent<HTMLFormElement>): void => {
    e.preventDefault();
    if (activeDraft.editingId) {
      updateMistake(activeDraft.editingId, {
        category: activeDraft.category,
        selectedText: activeDraft.selectedText,
        context: activeDraft.context,
      });
      actions.showToast?.(dict.mistakeUpdatedToast);
    } else {
      addMistake({
        category: activeDraft.category,
        selectedText: activeDraft.selectedText,
        context: activeDraft.context,
        location: activeDraft.location,
      });
      actions.showToast?.(dict.mistakeSavedToast(getMistakeCount()));
    }
    resetDraft();
    actions.setMistakeModalTab?.("queue");
    bumpMistakeRevision();
    actions.syncMistakeCountBadge?.();
    actions.rerenderActiveViews?.();
  };

  const handleContextKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      formRef.current?.requestSubmit();
    }
  };

  const handleImport = async (e: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const res = importMistakesJson(await file.text(), { merge: true });
      bumpMistakeRevision();
      actions.syncMistakeCountBadge?.();
      actions.rerenderActiveViews?.();
      actions.showToast?.(dict.mistakeImportedToast(res.imported));
    } catch {
      actions.showToast?.("Invalid JSON");
    }
  };

  const renderQueue = (): ReactNode => {
    const presentCats = new Set(allMistakes.map((m) => m.category));
    const effectiveFilter =
      mistakeFilterCategory !== "all" && !presentCats.has(mistakeFilterCategory as MistakeCategoryId)
        ? "all"
        : mistakeFilterCategory;
    const visibleMistakes: readonly MistakeRecord[] =
      effectiveFilter === "all"
        ? allMistakes
        : allMistakes.filter((m) => m.category === effectiveFilter);

    if (allMistakes.length === 0) {
      return (
        <div className="mistake-empty-box" dir={dir}>
          <p>{dict.mistakeEmptyState}</p>
          <div className="mistake-export-bar" dir={dir}>
            <button
              type="button"
              id="btn-mistake-start-report"
              className="kinyan-reveal-btn"
              onClick={() => {
                actions.setMistakeModalTab?.("report");
              }}
            >
              {dict.mistakesTabReport}
            </button>
            <label className="subtle-btn" style={{ cursor: "pointer" }}>
              <UploadIcon size={14} />
              {dict.mistakeImportJsonBtn}
              <input
                type="file"
                id="input-import-mistakes"
                accept="application/json"
                style={{ display: "none" }}
                onChange={(e) => {
                  void handleImport(e);
                }}
              />
            </label>
          </div>
        </div>
      );
    }

    const catCounts: Record<string, number> = {};
    for (const m of allMistakes) {
      catCounts[m.category] = (catCounts[m.category] ?? 0) + 1;
    }

    const handleCopyPrompt = (): void => {
      const text = formatMistakesForPrompt(visibleMistakes);
      if (typeof navigator.clipboard.writeText !== "function") {
        actions.showToast?.(dict.mistakeCopyErrorToast);
        return;
      }
      navigator.clipboard
        .writeText(text)
        .then(() => {
          actions.showToast?.(dict.mistakeCopiedPromptToast(visibleMistakes.length));
        })
        .catch(() => {
          actions.showToast?.(dict.mistakeCopyErrorToast);
        });
    };

    const handleCopyJson = (): void => {
      const text = exportMistakesJson(visibleMistakes);
      if (typeof navigator.clipboard.writeText !== "function") {
        actions.showToast?.(dict.mistakeCopyErrorToast);
        return;
      }
      navigator.clipboard
        .writeText(text)
        .then(() => {
          actions.showToast?.(dict.mistakeCopiedJsonToast);
        })
        .catch(() => {
          actions.showToast?.(dict.mistakeCopyErrorToast);
        });
    };

    const handleExportJson = (): void => {
      const blob = new Blob([exportMistakesJson(allMistakes)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `shem-mishmuel-mistakes-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(a.href);
    };

    return (
      <>
        <div className="mistake-export-bar" dir={dir}>
          <button type="button" id="btn-copy-mistakes-prompt" className="kinyan-reveal-btn" onClick={handleCopyPrompt}>
            <CopyIcon size={14} />
            {" "}
            {dict.mistakeCopyPromptBtn(visibleMistakes.length)}
          </button>
          <button type="button" id="btn-copy-mistakes-json" className="subtle-btn" onClick={handleCopyJson}>
            {dict.mistakeCopyJsonBtn}
          </button>
          <button type="button" id="btn-export-mistakes-json" className="subtle-btn" onClick={handleExportJson}>
            <DownloadIcon size={14} />
            {dict.mistakeExportJsonBtn}
          </button>
          <label className="subtle-btn" style={{ cursor: "pointer" }}>
            <UploadIcon size={14} />
            {dict.mistakeImportJsonBtn}
            <input
              type="file"
              id="input-import-mistakes"
              accept="application/json"
              style={{ display: "none" }}
              onChange={(e) => {
                void handleImport(e);
              }}
            />
          </label>
          <button
            type="button"
            id="btn-clear-mistakes"
            className="subtle-btn mistake-danger-btn"
            onClick={() => {
              actions.setMistakeConfirmClear?.(true);
            }}
          >
            <TrashIcon size={14} />
            {dict.mistakeClearAllBtn}
          </button>
        </div>

        {mistakeConfirmClear && (
          <div className="mistake-confirm-bar" dir={dir}>
            <span>{dict.mistakeClearConfirmPrompt(allMistakes.length)}</span>
            <div className="mistake-confirm-actions">
              <button
                type="button"
                id="btn-confirm-clear-mistakes"
                className="subtle-btn mistake-danger-btn"
                onClick={() => {
                  clearMistakes();
                  actions.setMistakeConfirmClear?.(false);
                  bumpMistakeRevision();
                  actions.syncMistakeCountBadge?.();
                  actions.rerenderActiveViews?.();
                  actions.showToast?.(dict.mistakeClearedToast);
                }}
              >
                {dict.mistakeClearConfirmBtn}
              </button>
              <button
                type="button"
                id="btn-cancel-clear-mistakes"
                className="subtle-btn"
                onClick={() => {
                  actions.setMistakeConfirmClear?.(false);
                }}
              >
                {dict.cancelBtn}
              </button>
            </div>
          </div>
        )}

        {Object.keys(catCounts).length >= 2 && (
          <div className="mistake-filter-row" dir={dir}>
            <button
              type="button"
              className={`prefs-opt-btn${effectiveFilter === "all" ? " active" : ""}`}
              data-mistake-filter="all"
              onClick={() => {
                actions.setMistakeFilterCategory?.("all");
              }}
            >
              {dict.mistakeFilterAll} ({allMistakes.length})
            </button>
            {MISTAKE_CATEGORIES.filter((c) => (catCounts[c.id] ?? 0) > 0).map((c) => (
              <button
                key={c.id}
                type="button"
                className={`prefs-opt-btn${effectiveFilter === c.id ? " active" : ""}`}
                data-mistake-filter={c.id}
                onClick={() => {
                  actions.setMistakeFilterCategory?.(c.id);
                }}
              >
                {isEn ? c.labelEn : c.labelHe} ({catCounts[c.id] ?? 0})
              </button>
            ))}
          </div>
        )}

        <div className="mistake-items-list">
          {visibleMistakes.map((item) => {
            const catLabel = getMistakeCategoryLabel(item.category, uiLang);
            const locSummary = actions.formatMistakeLocationSummary
              ? actions.formatMistakeLocationSummary(item.location)
              : item.location.maamarHeaderHe || item.location.maamarId || item.location.view;
            const ts = (item.createdAt || "").slice(0, 16).replace("T", " ");
            const targetMeta = buildMetaParts(item.location).join(" · ");
            return (
              <article key={item.id} className="mistake-item-card" dir={dir}>
                <div className="mistake-item-header">
                  <div className="mistake-item-badges">
                    <span className="mistake-cat-badge">{catLabel}</span>
                    {ts && (
                      <span className="mistake-item-time" dir="ltr">
                        {ts}
                      </span>
                    )}
                  </div>
                  <div className="mistake-item-actions">
                    <button
                      type="button"
                      className="seg-tool-btn"
                      data-edit-mistake={item.id}
                      aria-label={dict.mistakeEditBtn}
                      onClick={() => {
                        actions.setMistakeDraft?.({
                          editingId: item.id,
                          category: item.category,
                          selectedText: item.selectedText || "",
                          context: item.context || "",
                          location: item.location,
                        });
                        actions.setMistakeModalTab?.("report");
                      }}
                    >
                      {dict.mistakeEditBtn}
                    </button>
                    <button
                      type="button"
                      className="seg-tool-btn mistake-danger-btn"
                      data-delete-mistake={item.id}
                      aria-label={dict.deleteBtn}
                      onClick={() => {
                        removeMistake(item.id);
                        bumpMistakeRevision();
                        actions.syncMistakeCountBadge?.();
                        actions.rerenderActiveViews?.();
                        actions.showToast?.(dict.mistakeDeletedToast);
                      }}
                    >
                      {dict.deleteBtn}
                    </button>
                  </div>
                </div>
                {item.location.urlPath ? (
                  <a className="mistake-item-loc" href={item.location.urlPath} data-mistake-jump="1" dir="rtl">
                    {locSummary}
                  </a>
                ) : (
                  <div className="mistake-item-loc" dir="rtl">
                    {locSummary}
                  </div>
                )}
                {targetMeta && (
                  <div className="mistake-item-target" dir="auto">
                    {targetMeta}
                  </div>
                )}
                {item.selectedText && (
                  <div className="mistake-item-quote" dir="rtl">
                    “{item.selectedText}”
                  </div>
                )}
                {item.context && (
                  <div className="mistake-item-context" dir="auto">
                    {item.context}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      </>
    );
  };

  const loc = activeDraft.location;
  const locSummary = actions.formatMistakeLocationSummary
    ? actions.formatMistakeLocationSummary(loc)
    : loc.maamarHeaderHe || loc.maamarId || (isEn ? "Current Page" : "עמוד נוכחי");
  const targetBits: string[] = [];
  if (loc.targetType) targetBits.push(localizeMistakeToken(loc.targetType, isEn));
  if (loc.containerType && loc.containerType !== loc.targetType) {
    targetBits.push(localizeMistakeToken(loc.containerType, isEn));
  }
  targetBits.push(...buildMetaParts(loc));
  const aroundLine =
    loc.prefix || loc.suffix
      ? `${loc.prefix ? `…${loc.prefix} ` : ""}[${activeDraft.selectedText || "…"}]${loc.suffix ? ` ${loc.suffix}…` : ""}`
      : "";

  return (
    <>
      <div className="study-hub-tabs" role="tablist" dir={dir}>
        {tabs.map(([key, lbl]) => (
          <button
            key={key}
            type="button"
            className={`prefs-opt-btn${mistakeModalTab === key ? " active" : ""}`}
            role="tab"
            aria-selected={mistakeModalTab === key}
            data-mistake-tab={key}
            onClick={() => {
              actions.setMistakeConfirmClear?.(false);
              actions.setMistakeModalTab?.(key);
            }}
          >
            {lbl}
          </button>
        ))}
      </div>

      {mistakeModalTab === "report" ? (
        <form ref={formRef} id="mistake-report-form" className="mistake-form" dir={dir} onSubmit={handleSubmit}>
          <div className="mistake-location-card" dir={dir}>
            <div className="mistake-location-title">{dict.mistakeLocationLabel}</div>
            <div className="mistake-location-summary" dir="rtl">
              {locSummary}
            </div>
            {(targetBits.length > 0 || Boolean(loc.targetSnippet)) && (
              <div className="mistake-location-meta" dir={dir}>
                {targetBits.map((b, i) => (
                  <span key={`${b}-${String(i)}`} className="chain-chip" dir="auto">
                    {b}
                  </span>
                ))}
                {loc.targetSnippet && (
                  <span className="chain-chip" dir="rtl">
                    {loc.targetSnippet}
                  </span>
                )}
              </div>
            )}
            {aroundLine && (
              <div className="mistake-item-target" dir="rtl" style={{ marginTop: "0.35rem" }}>
                {aroundLine}
              </div>
            )}
          </div>

          <fieldset className="mistake-category-fieldset" dir={dir}>
            <legend className="mistake-field-label">{dict.mistakeCategoryLabel}</legend>
            <div className="mistake-category-grid">
              {MISTAKE_CATEGORIES.map((cat) => {
                const checked = activeDraft.category === cat.id;
                const lbl = isEn ? cat.labelEn : cat.labelHe;
                return (
                  <label key={cat.id} className={`mistake-cat-pill${checked ? " active" : ""}`}>
                    <input
                      type="radio"
                      className="sr-only"
                      name="mistake-category"
                      value={cat.id}
                      checked={checked}
                      onChange={() => {
                        actions.setMistakeDraft?.({ ...activeDraft, category: cat.id });
                      }}
                    />
                    <span>{lbl}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>

          <div className="mistake-field-group" dir={dir}>
            <label className="mistake-field-label" htmlFor="mistake-selected-input">
              {dict.mistakeSelectedTextLabel}
            </label>
            <textarea
              id="mistake-selected-input"
              className="mistake-textarea"
              rows={2}
              dir="auto"
              placeholder={dict.mistakeSelectedTextPlaceholder}
              value={activeDraft.selectedText}
              onChange={(e) => {
                actions.setMistakeDraft?.({ ...activeDraft, selectedText: e.target.value });
              }}
            />
          </div>

          <div className="mistake-field-group" dir={dir}>
            <label className="mistake-field-label" htmlFor="mistake-context-input">
              {dict.mistakeContextLabel}
            </label>
            <textarea
              id="mistake-context-input"
              className="mistake-textarea"
              rows={3}
              dir="auto"
              placeholder={dict.mistakeContextPlaceholder}
              value={activeDraft.context}
              onChange={(e) => {
                actions.setMistakeDraft?.({ ...activeDraft, context: e.target.value });
              }}
              onKeyDown={handleContextKeyDown}
            />
          </div>

          <div className="mistake-form-actions" dir={dir}>
            <button type="submit" className="kinyan-reveal-btn">
              {isEditing ? dict.mistakeUpdateBtn : dict.mistakeSubmitBtn}
            </button>
            {isEditing && (
              <button
                type="button"
                id="btn-cancel-mistake-edit"
                className="subtle-btn"
                onClick={() => {
                  resetDraft();
                  actions.setMistakeModalTab?.("queue");
                }}
              >
                {dict.cancelBtn}
              </button>
            )}
          </div>
        </form>
      ) : (
        renderQueue()
      )}
    </>
  );
}
