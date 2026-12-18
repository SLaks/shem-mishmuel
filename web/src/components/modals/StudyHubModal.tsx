import { useState, type ChangeEvent, type ReactNode } from "react";
import {
  exportStudyData,
  getAllNotes,
  getBookmarks,
  getLearnedSet,
  importStudyData,
} from "../../../study-store.js";
import {
  getAllDataModulePaths,
  loadData,
  queryClient,
  queryKeys,
} from "../../data/queries.ts";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { bumpStudyRevision, getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { StudyHubTab } from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";
import { CheckIcon, DownloadIcon, UploadIcon } from "../common/Icons.tsx";

export function StudyHubModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const studyHubTab = useAppSelector((s) => s.studyHubTab);
  const flatTocList = useAppSelector((s) => s.flatTocList);
  const tocById = useAppSelector((s) => s.tocById);
  // Subscribe to studyRevision so bookmark/note/learned/import changes re-render immediately.
  useAppSelector((s) => s.studyRevision);

  const [offlineStatus, setOfflineStatus] = useState("");

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";
  const actions = getAppBridgeActions();

  const bookmarks = getBookmarks();
  const allNotes = getAllNotes();
  const learned = getLearnedSet();

  const tabs: readonly (readonly [StudyHubTab, string])[] = [
    ["bookmarks", `${dict.studyTabBookmarks} (${String(bookmarks.length)})`],
    ["notes", `${dict.studyTabNotes} (${String(Object.keys(allNotes).length)})`],
    ["learned", `${dict.studyTabLearned} (${String(learned.size)}/${String(flatTocList.length)})`],
    ["backup", dict.studyTabBackup],
  ];

  const makeUrl = (maamarId: string, seg?: number, sub?: number | null): string =>
    actions.buildMaamarUrl
      ? actions.buildMaamarUrl(maamarId, { seg: seg ?? null, sub: sub ?? null })
      : `/maamar/${encodeURIComponent(maamarId)}`;

  const handleExport = (): void => {
    const blob = new Blob([exportStudyData()], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `shem-mishmuel-study-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const handleImport = async (e: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      importStudyData(await file.text());
      bumpStudyRevision();
      actions.rerenderActiveViews?.();
      actions.showToast?.("✓");
    } catch {
      actions.showToast?.("Invalid JSON");
    }
  };

  const handleCacheOffline = async (): Promise<void> => {
    const paths = getAllDataModulePaths();
    let done = 0;
    const total = paths.length;
    setOfflineStatus(dict.cacheOfflineProgress(0, total));
    let idx = 0;
    const worker = async (): Promise<void> => {
      while (idx < paths.length) {
        const relPath = paths[idx];
        idx += 1;
        if (!relPath) continue;
        try {
          await queryClient.query({
            queryKey: queryKeys.dataFile(relPath),
            queryFn: () => loadData(relPath),
          });
        } catch {
          // ignore individual failures
        }
        done += 1;
        if (done % 15 === 0 || done === total) {
          setOfflineStatus(done >= total ? dict.cacheOfflineDone : dict.cacheOfflineProgress(done, total));
        }
      }
    };
    await Promise.all(Array.from({ length: 12 }, worker));
    const loadedAssets = performance
      .getEntriesByType("resource")
      .map((entry) => entry.name)
      .filter((u) => u.startsWith(`${window.location.origin}/assets/`));
    await Promise.all(
      loadedAssets.map((u) =>
        fetch(u).catch(() => {
          // ignore cache fetch failure
        }),
      ),
    );
    setOfflineStatus(dict.cacheOfflineDone);
  };

  const notesList = Object.values(allNotes).sort((a, b) =>
    (b.updatedAt || "").localeCompare(a.updatedAt || ""),
  );
  const learnedPct = flatTocList.length > 0 ? Math.round((learned.size / flatTocList.length) * 100) : 0;

  return (
    <>
      <div className="study-hub-tabs" role="tablist" dir={dir}>
        {tabs.map(([key, lbl]) => (
          <button
            key={key}
            type="button"
            className={`prefs-opt-btn${studyHubTab === key ? " active" : ""}`}
            role="tab"
            aria-selected={studyHubTab === key}
            data-study-tab={key}
            onClick={() => {
              actions.setStudyHubTab?.(key);
            }}
          >
            {lbl}
          </button>
        ))}
      </div>

      <div className="search-results-list">
        {studyHubTab === "bookmarks" &&
          (bookmarks.length > 0 ? (
            bookmarks.map((b) => (
              <a
                key={`${b.maamarId}-${String(b.segIndex)}-${String(b.subIndex ?? "")}`}
                className="search-result-card"
                href={makeUrl(b.maamarId, b.segIndex, b.subIndex)}
                data-study-jump="1"
              >
                <div className="search-result-meta" dir="rtl">
                  {b.titleHe || b.maamarId} ·{" "}
                  {isEn ? `Seg. ${String(b.segIndex)}` : intToGematria(b.segIndex)}
                </div>
                {b.snippetHe && (
                  <div className="search-result-snippet" dir="rtl">
                    {b.snippetHe}
                  </div>
                )}
              </a>
            ))
          ) : (
            <p dir={dir} style={{ color: "var(--ink-muted)" }}>
              {isEn ? "No bookmarks yet." : "אין סימניות שמורות עדיין."}
            </p>
          ))}

        {studyHubTab === "notes" &&
          (notesList.length > 0 ? (
            notesList.map((n) => (
              <a
                key={`${n.maamarId}-${String(n.segIndex)}`}
                className="search-result-card"
                href={makeUrl(n.maamarId, n.segIndex)}
                data-study-jump="1"
              >
                <div className="search-result-meta" dir="rtl">
                  {n.titleHe || n.maamarId} ·{" "}
                  {isEn ? `Seg. ${String(n.segIndex)}` : intToGematria(n.segIndex)}
                </div>
                <div className="search-result-snippet" dir="rtl">
                  {n.text}
                </div>
              </a>
            ))
          ) : (
            <p dir={dir} style={{ color: "var(--ink-muted)" }}>
              {isEn ? "No personal notes yet." : "אין הערות אישיות עדיין."}
            </p>
          ))}

        {studyHubTab === "learned" && (
          <>
            <div className="yesod-card" dir={dir} style={{ marginBottom: "0.85rem" }}>
              <strong>
                {learned.size} / {flatTocList.length} ({learnedPct}%)
              </strong>
            </div>
            <div className="search-results-list">
              {Array.from(learned).map((id) => {
                const entry = tocById[id];
                if (!entry) return null;
                return (
                  <a key={id} className="search-result-card" href={makeUrl(id)} data-study-jump="1">
                    <div className="search-result-meta" dir="rtl" style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
                      <CheckIcon size={13} />
                      {entry.header_he}
                    </div>
                  </a>
                );
              })}
            </div>
          </>
        )}

        {studyHubTab === "backup" && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.7rem" }} dir={dir}>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <button type="button" id="btn-export-study" className="subtle-btn" onClick={handleExport}>
                <DownloadIcon size={14} />
                {dict.exportJsonBtn}
              </button>
              <label className="subtle-btn" style={{ cursor: "pointer" }}>
                <UploadIcon size={14} />
                {dict.importJsonBtn}
                <input
                  type="file"
                  id="input-import-study"
                  accept="application/json"
                  style={{ display: "none" }}
                  onChange={(e) => {
                    void handleImport(e);
                  }}
                />
              </label>
            </div>
            <button
              type="button"
              id="btn-cache-offline"
              className="kinyan-reveal-btn"
              onClick={() => {
                void handleCacheOffline();
              }}
            >
              <DownloadIcon size={14} />
              {" "}
              {dict.cacheOfflineBtn}
            </button>
            <div id="offline-cache-status" className="toc-meta-mini">
              {offlineStatus}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
