import { useEffect, useState, type ChangeEvent, type ReactNode } from "react";
import {
  clearStudyTable,
  exportStudyData,
  getAllHighlights,
  getAllNotes,
  getBookmarks,
  getChazarahCards,
  getLearnedSet,
  getStudyTableItems,
  importStudyData,
  moveStudyTableItemPosition,
  removeSegmentHighlight,
  removeStudyTableItem,
  reorderStudyTableItem,
  updateChazarahCard,
  upsertChazarahCards,
} from "../../../study-store.ts";
import {
  ensureAssetManifestLoaded,
  getAllDataModulePaths,
  getAssetManifest,
  streamPathsToOfflineCache,
} from "../../data/queries.ts";
import { getUiDir, getUiStrings, sectionTitleUi } from "../../i18n/strings.ts";
import {
  formatByteSizeUi,
  selectOfflinePackPaths,
  sumPackBytes,
  type OfflinePackScope,
} from "../../lib/assetManifest.ts";
import {
  exportSefariaSourceSheetJson,
  exportStudyTableMarkdown,
  generateChazarahCardsForMaamar,
  getDueChazarahCards,
  linearizeStudyTableItems,
  rateChazarahCard,
} from "../../lib/chazarahAndTable.ts";
import { bumpStudyRevision, getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import type { StudyHubTab } from "../../types/corpus.ts";
import { intToGematria } from "../../utils/format.ts";
import { CheckIcon, CloseIcon, DownloadIcon, PrintIcon, UploadIcon } from "../common/Icons.tsx";

export function StudyHubModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const studyHubTab = useAppSelector((s) => s.studyHubTab);
  const flatTocList = useAppSelector((s) => s.flatTocList);
  const tocById = useAppSelector((s) => s.tocById);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  // Subscribe to studyRevision so bookmark/note/learned/chazarah/table/import changes re-render immediately.
  useAppSelector((s) => s.studyRevision);

  const [offlineStatus, setOfflineStatus] = useState("");
  const [offlineScope, setOfflineScope] = useState<OfflinePackScope>("section");
  const [revealedCardIds, setRevealedCardIds] = useState<Readonly<Record<string, boolean>>>({});
  const [practiceAll, setPracticeAll] = useState(false);
  const [sheetTitle, setSheetTitle] = useState("");
  const [loadedAssetManifest, setLoadedAssetManifest] = useState(() => getAssetManifest());

  useEffect(() => {
    if (loadedAssetManifest !== null) return;
    let active = true;
    void ensureAssetManifestLoaded().then((doc) => {
      if (active && doc !== null) {
        setLoadedAssetManifest(doc);
      }
    });
    return () => {
      active = false;
    };
  }, [loadedAssetManifest]);

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const isEn = uiLang === "en";
  const actions = getAppBridgeActions();

  const bookmarks = getBookmarks();
  const allNotes = getAllNotes();
  const allHighlightsMap = getAllHighlights();
  const highlightsList: {
    readonly maamarId: string;
    readonly segIndex: number;
    readonly text: string;
    readonly createdAt: string;
    readonly titleHe: string;
  }[] = [];
  for (const [k, items] of Object.entries(allHighlightsMap)) {
    const sepIdx = k.lastIndexOf(":");
    if (sepIdx <= 0) continue;
    const mid = k.slice(0, sepIdx);
    const sIdx = Number(k.slice(sepIdx + 1));
    if (!Number.isFinite(sIdx)) continue;
    const tHe = tocById[mid]?.header_he ?? mid;
    for (const hl of items) {
      highlightsList.push({
        maamarId: mid,
        segIndex: sIdx,
        text: hl.text,
        createdAt: hl.createdAt,
        titleHe: tHe,
      });
    }
  }
  highlightsList.sort((a, b) => (b.createdAt || "").localeCompare(a.createdAt || ""));
  const notesAndHighlightsTotal = Object.keys(allNotes).length + highlightsList.length;
  const learned = getLearnedSet();
  const chazarahCards = getChazarahCards();
  const dueChazarah = getDueChazarahCards(chazarahCards);
  const tableItems = getStudyTableItems();
  const linearizedTable = linearizeStudyTableItems(tableItems, "tray");

  const tabs: readonly (readonly [StudyHubTab, string])[] = [
    ["bookmarks", `${dict.studyTabBookmarks} (${String(bookmarks.length)})`],
    ["notes", `${dict.studyTabNotes} (${String(notesAndHighlightsTotal)})`],
    ["learned", `${dict.studyTabLearned} (${String(learned.size)}/${String(flatTocList.length)})`],
    [
      "chazarah",
      isEn
        ? `Chazarah (${String(dueChazarah.length)})`
        : `חזרה (${String(dueChazarah.length)})`,
    ],
    [
      "table",
      isEn
        ? `Study Table (${String(tableItems.length)})`
        : `שולחן לימוד (${String(tableItems.length)})`,
    ],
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

  const activeSectionId =
    (currentMaamar !== null ? tocById[currentMaamar.maamar_id]?.section_id : undefined) ??
    flatTocList[0]?.section_id ??
    null;
  const activeSectionTitleHe =
    (activeSectionId !== null
      ? flatTocList.find((e) => e.section_id === activeSectionId)?.section_title_he
      : undefined) ?? "";
  const activeSectionLabel =
    activeSectionId !== null
      ? sectionTitleUi(uiLang, activeSectionId, activeSectionTitleHe || activeSectionId)
      : "";

  const allOfflinePaths = getAllDataModulePaths();
  const assetManifest = loadedAssetManifest ?? getAssetManifest();
  const indexesPaths = selectOfflinePackPaths(allOfflinePaths, "indexes", activeSectionId);
  const sectionPaths = selectOfflinePackPaths(allOfflinePaths, "section", activeSectionId);
  const effectiveOfflineScope: OfflinePackScope =
    offlineScope === "section" && (activeSectionId === null || activeSectionLabel === "")
      ? "indexes"
      : offlineScope;
  const targetOfflinePaths = selectOfflinePackPaths(
    allOfflinePaths,
    effectiveOfflineScope,
    activeSectionId,
  );

  const indexesSizeUi = formatByteSizeUi(sumPackBytes(indexesPaths, assetManifest));
  const sectionSizeUi = formatByteSizeUi(sumPackBytes(sectionPaths, assetManifest));
  const fullSizeUi = formatByteSizeUi(sumPackBytes(allOfflinePaths, assetManifest));

  const handleCacheOffline = async (): Promise<void> => {
    const paths = selectOfflinePackPaths(
      getAllDataModulePaths(),
      effectiveOfflineScope,
      activeSectionId,
    );
    const total = paths.length;
    setOfflineStatus(dict.cacheOfflineProgress(0, total));
    const res = await streamPathsToOfflineCache(paths, {
      concurrency: 10,
      onProgress: (done, tot) => {
        if (done === 0 || done % 15 === 0 || done === tot) {
          setOfflineStatus(
            done >= tot ? dict.cacheOfflineDone : dict.cacheOfflineProgress(done, tot),
          );
        }
      },
    });
    if (res.quotaExceeded === true) {
      const neededUi = formatByteSizeUi(res.neededBytes ?? 0);
      const availUi = formatByteSizeUi(res.availableBytes ?? 0);
      setOfflineStatus(
        isEn
          ? `Insufficient browser storage (${availUi} free, ${neededUi} required). Select a smaller offline pack.`
          : `אין די שטח אחסון בדפדפן (${availUi} פנויים, נדרשים ${neededUi}). בחרו חבילת אופליין מצומצמת יותר.`,
      );
      return;
    }
    setOfflineStatus(dict.cacheOfflineDone);
  };

  const handleCopyMarkdown = async (): Promise<void> => {
    const md = exportStudyTableMarkdown(tableItems, sheetTitle, uiLang, "tray");
    try {
      await navigator.clipboard.writeText(md);
      actions.showToast?.(isEn ? "Copied Markdown" : "הועתק בפורמט Markdown");
    } catch {
      const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `shem-mishmuel-sheet-${new Date().toISOString().slice(0, 10)}.md`;
      a.click();
      URL.revokeObjectURL(a.href);
    }
  };

  const handleExportSefariaJson = (): void => {
    const doc = exportSefariaSourceSheetJson(tableItems, sheetTitle, "tray");
    const blob = new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `shem-mishmuel-sefaria-sheet-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
    actions.showToast?.(isEn ? "Exported Sefaria Source Sheet JSON" : "יוצא דף מקורות לספאריא");
  };

  const notesList = Object.values(allNotes).sort((a, b) =>
    (b.updatedAt || "").localeCompare(a.updatedAt || ""),
  );
  const learnedPct = flatTocList.length > 0 ? Math.round((learned.size / flatTocList.length) * 100) : 0;
  const activeReviewQueue = practiceAll ? chazarahCards : dueChazarah;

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
          (notesList.length > 0 || highlightsList.length > 0 ? (
            <>
              {notesList.map((n) => (
                <a
                  key={`note-${n.maamarId}-${String(n.segIndex)}`}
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
              ))}
              {highlightsList.map((hl) => (
                <div
                  key={`hl-${hl.maamarId}-${String(hl.segIndex)}-${hl.createdAt}-${hl.text.slice(0, 16)}`}
                  className="search-result-card"
                  data-study-highlight-card="1"
                  style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "0.5rem" }}
                >
                  <a
                    href={makeUrl(hl.maamarId, hl.segIndex)}
                    data-study-jump="1"
                    style={{ flex: 1, textDecoration: "none", color: "inherit" }}
                  >
                    <div className="search-result-meta" dir="rtl">
                      <span className="occ-chip" style={{ marginInlineEnd: "0.35rem" }}>
                        {dict.highlightBtn}
                      </span>
                      {hl.titleHe} ·{" "}
                      {isEn ? `Seg. ${String(hl.segIndex)}` : intToGematria(hl.segIndex)}
                    </div>
                    <div className="search-result-snippet" dir="rtl">
                      <mark>{hl.text}</mark>
                    </div>
                  </a>
                  <button
                    type="button"
                    className="seg-tool-btn"
                    data-remove-study-highlight="1"
                    aria-label={dict.deleteBtn}
                    onClick={() => {
                      removeSegmentHighlight(hl.maamarId, hl.segIndex, hl.text);
                      bumpStudyRevision();
                    }}
                  >
                    <CloseIcon size={13} />
                  </button>
                </div>
              ))}
            </>
          ) : (
            <p dir={dir} style={{ color: "var(--ink-muted)" }}>
              {isEn ? "No personal notes or highlights yet." : "אין הערות אישיות או הדגשות עדיין."}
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
                    <div
                      className="search-result-meta"
                      dir="rtl"
                      style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}
                    >
                      <CheckIcon size={13} />
                      {entry.header_he}
                    </div>
                  </a>
                );
              })}
            </div>
          </>
        )}

        {studyHubTab === "chazarah" && (
          <div className="chazarah-panel" dir={dir}>
            <div className="chazarah-header">
              <p className="dynasty-sub" style={{ margin: 0 }}>
                {isEn
                  ? "Quiet Pre-Shabbos Chazarah: spaced recall cards derived from discourses you mark Learned (1d → 7d → 30d → annual cycle). Local-only, zero streaks."
                  : "חזרה שקטה לערב שבת: כרטיסיות שינון מתוך מאמרים שסימנת כנלמדו (יום ← שבוע ← חודש ← מחזור הפרשה הבא)."}
              </p>
              <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
                {currentMaamar !== null && (
                  <button
                    type="button"
                    className="subtle-btn"
                    onClick={() => {
                      upsertChazarahCards(generateChazarahCardsForMaamar(currentMaamar));
                      bumpStudyRevision();
                      actions.showToast?.(
                        isEn ? "Added Chazarah cards for current maamar" : "נוספו כרטיסיות חזרה למאמר הנוכחי",
                      );
                    }}
                  >
                    {isEn ? "+ Add current maamar" : "+ הוסף מאמר נוכחי"}
                  </button>
                )}
                {chazarahCards.length > 0 && (
                  <button
                    type="button"
                    className={`subtle-btn${practiceAll ? " active" : ""}`}
                    aria-pressed={practiceAll}
                    onClick={() => {
                      setPracticeAll((p) => !p);
                    }}
                  >
                    {practiceAll
                      ? isEn
                        ? `Due only (${String(dueChazarah.length)})`
                        : `מיועדים לחזרה (${String(dueChazarah.length)})`
                      : isEn
                        ? `Show all (${String(chazarahCards.length)})`
                        : `הצג הכל (${String(chazarahCards.length)})`}
                  </button>
                )}
              </div>
            </div>

            {activeReviewQueue.length === 0 ? (
              <p style={{ color: "var(--ink-muted)" }}>
                {chazarahCards.length === 0
                  ? isEn
                    ? "Mark a maamar as Learned (or click '+ Add current maamar') to generate quiet Chazarah cards."
                    : "סמנו מאמר כ״נלמד״ (או לחצו ״+ הוסף מאמר נוכחי״) ליצירת כרטיסיות חזרה שקטות."
                  : isEn
                    ? "All Chazarah cards are up to date for now. Toggle 'Show all' to review early."
                    : "כל כרטיסיות החזרה מעודכנות לעת עתה. ניתן ללחוץ ״הצג הכל״ לחזרה מוקדמת."}
              </p>
            ) : (
              <div className="chazarah-cards-list">
                {activeReviewQueue.slice(0, 12).map((card) => {
                  const isRevealed = revealedCardIds[card.cardId] === true;
                  return (
                    <article key={card.cardId} className="chazarah-card" dir={dir}>
                      <div className="chazarah-card-meta">
                        <a
                          href={makeUrl(card.maamarId, card.segIndex)}
                          className="ext-link"
                          data-study-jump="1"
                          dir="rtl"
                        >
                          {card.maamarTitleHe}
                        </a>
                        <span className="occ-chip">
                          {card.kind === "kushya"
                            ? isEn
                              ? "Kushya"
                              : "קושיא"
                            : card.kind === "mashal"
                              ? isEn
                                ? "Mashal"
                                : "משל"
                              : isEn
                                ? "Core Yesod"
                                : "יסוד מרכזי"}
                        </span>
                      </div>
                      <p className="chazarah-prompt" dir="rtl">
                        {card.promptHe}
                      </p>
                      {!isRevealed ? (
                        <button
                          type="button"
                          className="kinyan-reveal-btn"
                          onClick={() => {
                            setRevealedCardIds((prev) => ({ ...prev, [card.cardId]: true }));
                          }}
                        >
                          {isEn ? "Reveal Answer" : "הצג תשובה"}
                        </button>
                      ) : (
                        <div className="chazarah-answer-box">
                          <p className="chazarah-answer" dir="rtl">
                            {card.answerHe}
                          </p>
                          <div className="chazarah-rate-row">
                            <button
                              type="button"
                              className="kinyan-reveal-btn"
                              onClick={() => {
                                updateChazarahCard(rateChazarahCard(card, "remembered"));
                                setRevealedCardIds((prev) => ({ ...prev, [card.cardId]: false }));
                                bumpStudyRevision();
                              }}
                            >
                              {isEn ? "Remembered" : "זכרתי"}
                            </button>
                            <button
                              type="button"
                              className="subtle-btn"
                              onClick={() => {
                                updateChazarahCard(rateChazarahCard(card, "review_again"));
                                setRevealedCardIds((prev) => ({ ...prev, [card.cardId]: false }));
                                bumpStudyRevision();
                              }}
                            >
                              {isEn ? "Review again" : "לחזור שוב"}
                            </button>
                          </div>
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {studyHubTab === "table" && (
          <div className="study-table-panel" dir={dir}>
            <div className="study-table-toolbar">
              <input
                type="text"
                className="toc-search-input"
                value={sheetTitle}
                onChange={(e) => {
                  setSheetTitle(e.target.value);
                }}
                placeholder={isEn ? "Source sheet title..." : "כותרת דף המקורות..."}
                aria-label={isEn ? "Source sheet title" : "כותרת דף המקורות"}
              />
              <div className="study-table-actions">
                <button
                  type="button"
                  className="subtle-btn"
                  disabled={tableItems.length === 0}
                  onClick={() => {
                    void handleCopyMarkdown();
                  }}
                >
                  {isEn ? "Copy Markdown" : "העתק Markdown"}
                </button>
                <button
                  type="button"
                  className="subtle-btn"
                  disabled={tableItems.length === 0}
                  onClick={handleExportSefariaJson}
                >
                  <DownloadIcon size={13} />
                  {isEn ? <>Sefaria Sheet (<bdi dir="ltr">.json</bdi>)</> : <>דף ספאריא (<bdi dir="ltr">.json</bdi>)</>}
                </button>
                <button
                  type="button"
                  className="subtle-btn"
                  disabled={tableItems.length === 0}
                  onClick={() => {
                    window.print();
                  }}
                >
                  <PrintIcon size={13} />
                  {isEn ? "Print" : "הדפסה"}
                </button>
                {tableItems.length > 0 && (
                  <button
                    type="button"
                    className="subtle-btn"
                    onClick={() => {
                      clearStudyTable();
                      bumpStudyRevision();
                    }}
                  >
                    {isEn ? "Clear" : "נקה"}
                  </button>
                )}
              </div>
            </div>

            {linearizedTable.length === 0 ? (
              <p style={{ color: "var(--ink-muted)" }}>
                {isEn
                  ? "Your Study Table is empty. Click '+ Study Table' in any maamar to pin passages and export a Sefaria Source Sheet or Markdown."
                  : "שולחן הלימוד ריק. לחצו על ״+ לשולחן״ בכל מאמר כדי להצמיד מקורות ולייצא דף מקורות לספאריא או Markdown."}
              </p>
            ) : (
              <div className="study-table-board" role="list" dir={dir}>
                {linearizedTable.map((item, idx) => (
                  <article key={item.id} className="study-table-card" role="listitem" dir={dir}>
                    <div className="study-table-card-head">
                      <span className="occ-chip">#{String(idx + 1)}</span>
                      <a
                        href={makeUrl(item.maamarId, item.segIndex)}
                        className="ext-link"
                        data-study-jump="1"
                        dir="rtl"
                      >
                        {item.titleHe}
                      </a>
                      <div className="study-table-card-controls">
                        <button
                          type="button"
                          className="seg-tool-btn"
                          aria-label={isEn ? "Move earlier" : "הזז מעלה"}
                          disabled={idx === 0}
                          onClick={() => {
                            reorderStudyTableItem(item.id, -1);
                            moveStudyTableItemPosition(item.id, item.x, Math.max(0, item.y - 120));
                            bumpStudyRevision();
                          }}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          className="seg-tool-btn"
                          aria-label={isEn ? "Move later" : "הזז מטה"}
                          disabled={idx === linearizedTable.length - 1}
                          onClick={() => {
                            reorderStudyTableItem(item.id, 1);
                            moveStudyTableItemPosition(item.id, item.x, item.y + 120);
                            bumpStudyRevision();
                          }}
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          className="seg-tool-btn"
                          aria-label={isEn ? "Remove from Study Table" : "הסר משולחן הלימוד"}
                          onClick={() => {
                            removeStudyTableItem(item.id);
                            bumpStudyRevision();
                          }}
                        >
                          <CloseIcon size={13} />
                        </button>
                      </div>
                    </div>
                    <p className="study-table-card-body" dir="rtl">
                      {item.textHe}
                    </p>
                    {item.sourceRef && (
                      <div className="toc-meta-mini" dir="ltr">
                        {item.sourceRef}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}
          </div>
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
            <div
              role="group"
              aria-label={isEn ? "Offline download scope" : "היקף שמירה לקריאה אופליין"}
              style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}
            >
              <button
                type="button"
                className={`prefs-opt-btn${effectiveOfflineScope === "indexes" ? " active" : ""}`}
                aria-pressed={effectiveOfflineScope === "indexes"}
                data-offline-scope="indexes"
                onClick={() => {
                  setOfflineScope("indexes");
                }}
              >
                {isEn ? "Core Indexes" : "מפתחות בלבד"}
                {indexesSizeUi !== "" ? ` (${indexesSizeUi})` : ""}
              </button>
              {activeSectionId !== null && activeSectionLabel !== "" && (
                <button
                  type="button"
                  className={`prefs-opt-btn${effectiveOfflineScope === "section" ? " active" : ""}`}
                  aria-pressed={effectiveOfflineScope === "section"}
                  data-offline-scope="section"
                  onClick={() => {
                    setOfflineScope("section");
                  }}
                >
                  {isEn ? "Current Section: " : "מדור נוכחי: "}
                  <bdi dir="rtl">{activeSectionLabel}</bdi>
                  {sectionSizeUi !== "" ? ` (${sectionSizeUi})` : ""}
                </button>
              )}
              <button
                type="button"
                className={`prefs-opt-btn${effectiveOfflineScope === "full" ? " active" : ""}`}
                aria-pressed={effectiveOfflineScope === "full"}
                data-offline-scope="full"
                onClick={() => {
                  setOfflineScope("full");
                }}
              >
                {isEn ? "Full Sefer" : "כל הספר"}
                {fullSizeUi !== "" ? ` (${fullSizeUi})` : ""}
              </button>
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
              {effectiveOfflineScope === "full"
                ? dict.cacheOfflineBtn
                : effectiveOfflineScope === "section"
                  ? isEn
                    ? "Save Current Section Offline"
                    : "שמור מדור נוכחי לקריאה אופליין"
                  : isEn
                    ? "Save Core Indexes Offline"
                    : "שמור מפתחות לקריאה אופליין"}
              {targetOfflinePaths.length > 0
                ? ` (${String(targetOfflinePaths.length)})`
                : ""}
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
