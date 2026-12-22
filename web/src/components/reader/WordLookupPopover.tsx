import { queryOptions, useQuery } from "@tanstack/react-query";
import { memo, useMemo, useState, type ReactNode } from "react";
import {
  biureiMusagimQueryOptions,
  concordanceTermsQueryOptions,
  hasDataModule,
} from "../../data/queries.ts";
import {
  MUSAG_DOMAIN_META,
  findMusagForCandidates,
  type BiureiMusagimDocument,
} from "../../lib/biureiMusagim.ts";
import {
  getUiDir,
  getUiStrings,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import { getAppBridgeActions, useAppSelector } from "../../state/appBridge.ts";
import { intToGematria, safeHttpUrl, stripNikudStr } from "../../utils/format.ts";
import { CloseIcon, ExternalLinkIcon } from "../common/Icons.tsx";

export interface ConcordanceTermOccurrence {
  readonly maamar_id: string;
  readonly seg_index: number;
  readonly snippet_he?: string;
  readonly step_he?: string;
}

export interface ConcordanceTermEntry {
  readonly stem?: string;
  readonly term_he?: string;
  readonly gloss_he?: string;
  readonly df?: number;
  readonly count?: number;
  readonly total_count?: number;
  readonly occurrences: readonly ConcordanceTermOccurrence[];
}

export interface ConcordanceTermsPayload {
  readonly terms?:
    | Readonly<Record<string, ConcordanceTermEntry | readonly ConcordanceTermOccurrence[]>>
    | readonly ConcordanceTermEntry[];
  readonly entries?: Readonly<Record<string, readonly ConcordanceTermOccurrence[]>>;
}

export interface SanitizedLexiconEntry {
  readonly headword: string;
  readonly lexiconName: string;
  readonly languageCode?: string;
  readonly definitions: readonly string[];
  readonly sefariaUrl?: string;
}

export interface WordLookupPopoverProps {
  readonly generateWordCandidates: (rawWord: string) => readonly string[];
  readonly fetchLiveSefariaWords: (
    word: string,
    lookupRef: string | undefined,
    signal?: AbortSignal,
  ) => Promise<{
    readonly status: "ok" | "offline" | "empty";
    readonly entries: readonly SanitizedLexiconEntry[];
  }>;
}

function normalizeLookupStem(raw: string): string {
  return stripNikudStr(raw)
    .replace(/[^\u05D0-\u05EA"'״׳־]/g, "")
    .replace(/־/g, "")
    .trim();
}

export const WordLookupPopover = memo(function WordLookupPopover({
  generateWordCandidates,
  fetchLiveSefariaWords,
}: WordLookupPopoverProps): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const target = useAppSelector((s) => s.wordLookupTarget);
  const currentMaamar = useAppSelector((s) => s.currentMaamar);
  const tocById = useAppSelector((s) => s.tocById);
  const manifest = useAppSelector((s) => s.manifest);

  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  const [activeTabByWord, setActiveTabByWord] = useState<
    Readonly<Record<string, "musag" | "corpus" | "lexicon">>
  >({});

  const targetKey = target !== null ? `${target.rawWord}:${String(target.segIndex)}` : "";

  const concordancePath =
    manifest?.entrypoints.concordance_terms ?? "data/indexes/concordance_terms.json";
  const hasConcordanceFile = hasDataModule(concordancePath);

  const musagimPath =
    manifest?.entrypoints.biurei_musagim ?? "data/indexes/biurei_musagim.json";
  const hasMusagimFile = hasDataModule(musagimPath);

  const { data: concordanceDoc } = useQuery({
    ...concordanceTermsQueryOptions<ConcordanceTermsPayload>(concordancePath),
    enabled: target !== null && hasConcordanceFile,
  });

  const { data: musagimDoc } = useQuery({
    ...biureiMusagimQueryOptions<BiureiMusagimDocument>(musagimPath),
    enabled: target !== null && hasMusagimFile,
  });

  const candidates = useMemo<readonly string[]>(() => {
    if (target === null) return [];
    const base = normalizeLookupStem(target.rawWord);
    const fromEngine = generateWordCandidates(base);
    const uniq = new Set<string>();
    if (base.length >= 2) uniq.add(base);
    for (const c of fromEngine) {
      const clean = normalizeLookupStem(c);
      if (clean.length >= 2) uniq.add(clean);
    }
    return [...uniq];
  }, [generateWordCandidates, target]);

  const displayStems = useMemo<readonly string[]>(() => {
    const out: string[] = [];
    const seenConsonants = new Set<string>();
    const headConsonants = target !== null ? normalizeLookupStem(target.pointedWord).replace(/["'״׳]/g, "") : "";
    if (headConsonants !== "") seenConsonants.add(headConsonants);
    for (const c of candidates) {
      const cons = c.replace(/["'״׳]/g, "");
      if (cons === "" || seenConsonants.has(cons)) continue;
      seenConsonants.add(cons);
      out.push(c);
    }
    return out;
  }, [candidates, target]);

  const matchedMusag = useMemo(
    () => findMusagForCandidates(musagimDoc, candidates),
    [candidates, musagimDoc],
  );

  const defaultTab: "musag" | "corpus" = matchedMusag !== null ? "musag" : "corpus";
  const activeTab: "musag" | "corpus" | "lexicon" =
    targetKey !== "" ? (activeTabByWord[targetKey] ?? defaultTab) : defaultTab;

  const localMaamarHits = useMemo(() => {
    if (target === null || currentMaamar === null || candidates.length === 0) {
      return [];
    }
    const hits: { readonly segIndex: number; readonly stepHe: string; readonly snippetHe: string }[] = [];
    for (const seg of currentMaamar.segments) {
      const cleanRaw = stripNikudStr(seg.source_raw);
      const matched = candidates.find((cand) => cleanRaw.includes(cand));
      if (matched !== undefined) {
        const pos = cleanRaw.indexOf(matched);
        const start = Math.max(0, pos - 32);
        const end = Math.min(cleanRaw.length, pos + matched.length + 44);
        hits.push({
          segIndex: seg.seg_index,
          stepHe: seg.step_he ?? "",
          snippetHe: `${start > 0 ? "…" : ""}${cleanRaw.slice(start, end)}${end < cleanRaw.length ? "…" : ""}`,
        });
      }
    }
    return hits;
  }, [candidates, currentMaamar, target]);

  const corpusIndexHits = useMemo<readonly ConcordanceTermOccurrence[]>(() => {
    if (target === null || concordanceDoc === undefined || candidates.length === 0) {
      return [];
    }
    const out: ConcordanceTermOccurrence[] = [];
    const seen = new Set<string>();
    const pushOcc = (occ: ConcordanceTermOccurrence): void => {
      if (occ.maamar_id === currentMaamar?.maamar_id) return;
      const k = `${occ.maamar_id}:${String(occ.seg_index)}`;
      if (seen.has(k)) return;
      seen.add(k);
      out.push(occ);
    };

    const termsField = concordanceDoc.terms;
    if (Array.isArray(termsField)) {
      const candSet = new Set(candidates);
      for (const entry of termsField as readonly ConcordanceTermEntry[]) {
        const key = normalizeLookupStem(entry.stem ?? entry.term_he ?? "");
        if (candSet.has(key)) {
          for (const occ of entry.occurrences) pushOcc(occ);
        }
      }
    } else if (termsField !== undefined) {
      const rec = termsField as Readonly<
        Record<string, ConcordanceTermEntry | readonly ConcordanceTermOccurrence[]>
      >;
      for (const cand of candidates) {
        const found = rec[cand];
        if (found === undefined) continue;
        const occs = Array.isArray(found)
          ? (found as readonly ConcordanceTermOccurrence[])
          : ((found as ConcordanceTermEntry).occurrences);
        for (const occ of occs) pushOcc(occ);
      }
    }

    if (concordanceDoc.entries !== undefined) {
      for (const cand of candidates) {
        for (const occ of concordanceDoc.entries[cand] ?? []) {
          pushOcc(occ);
        }
      }
    }
    return out.slice(0, 18);
  }, [candidates, concordanceDoc, currentMaamar?.maamar_id, target]);

  const corpusGlossaryHint = useMemo<string>(() => {
    if (target === null || concordanceDoc === undefined || candidates.length === 0) {
      return "";
    }
    const termsField = concordanceDoc.terms;
    if (termsField !== undefined && !Array.isArray(termsField)) {
      const rec = termsField as Readonly<
        Record<string, ConcordanceTermEntry | readonly ConcordanceTermOccurrence[]>
      >;
      for (const cand of candidates) {
        const found = rec[cand];
        if (found !== undefined && !Array.isArray(found)) {
          const gloss = ((found as ConcordanceTermEntry).gloss_he ?? "").trim();
          if (gloss !== "") return gloss;
        }
      }
    }
    return "";
  }, [candidates, concordanceDoc, target]);

  const lookupWord = target !== null ? normalizeLookupStem(target.rawWord) : "";
  const lookupRef = target?.sefariaRef;

  const { data: lexiconResult, isLoading: lexiconLoading } = useQuery({
    ...queryOptions({
      queryKey: ["sefariaWordsLive", lookupWord, lookupRef ?? ""] as const,
      queryFn: ({ signal }) => fetchLiveSefariaWords(lookupWord, lookupRef, signal),
    }),
    enabled: target !== null && activeTab === "lexicon" && lookupWord.length >= 2,
  });

  if (target === null) return null;

  const totalCorpusCount = localMaamarHits.length + corpusIndexHits.length;
  const clampedLeft =
    typeof window !== "undefined"
      ? Math.round(Math.max(12, Math.min(window.innerWidth - 392, target.left - 180)))
      : 24;
  const clampedTop =
    typeof window !== "undefined"
      ? Math.round(Math.max(60, Math.min(window.innerHeight - 360, target.top + 14)))
      : 100;

  return (
    <aside
      id="word-lookup-popover"
      className="word-lookup-popover no-print"
      role="dialog"
      aria-label={dict.wordLookupDialogTitle(target.pointedWord)}
      dir={dir}
      style={{ left: `${String(clampedLeft)}px`, top: `${String(clampedTop)}px` }}
    >
      <header className="word-lookup-header" dir={dir}>
        <div className="word-lookup-headword-group">
          <strong className="word-lookup-headword" dir="rtl">
            {target.pointedWord}
          </strong>
          {displayStems.length > 0 && (
            <span className="word-lookup-stems" dir="rtl">
              ({displayStems.slice(0, 3).join(" · ")})
            </span>
          )}
        </div>
        <button
          type="button"
          className="seg-tool-btn"
          aria-label={dict.closeAria}
          title={dict.closeAria}
          onClick={() => actions.openWordLookup?.(null)}
        >
          <CloseIcon size={14} />
        </button>
      </header>

      <div className="word-lookup-tabs" role="tablist" dir={dir}>
        {matchedMusag !== null && (
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "musag"}
            className={`prefs-opt-btn${activeTab === "musag" ? " active" : ""}`}
            onClick={() => {
              setActiveTabByWord((prev) => ({ ...prev, [targetKey]: "musag" }));
            }}
          >
            {uiLang === "en" ? "Concept Primer" : "ביאור מושג"}
          </button>
        )}
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "corpus"}
          className={`prefs-opt-btn${activeTab === "corpus" ? " active" : ""}`}
          onClick={() => {
            setActiveTabByWord((prev) => ({ ...prev, [targetKey]: "corpus" }));
          }}
        >
          {dict.wordLookupTabCorpus(totalCorpusCount)}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "lexicon"}
          className={`prefs-opt-btn${activeTab === "lexicon" ? " active" : ""}`}
          onClick={() => {
            setActiveTabByWord((prev) => ({ ...prev, [targetKey]: "lexicon" }));
          }}
        >
          {dict.wordLookupTabLexicon}
        </button>
      </div>

      <div className="word-lookup-body" role="tabpanel" dir={dir}>
        {activeTab === "musag" && matchedMusag !== null ? (
          <div className="musag-popover-body" dir={dir}>
            <div className="musag-popover-head">
              <strong dir="rtl">{matchedMusag.term_pointed_he}</strong>
              {uiLang === "en" && <span> ({matchedMusag.translit_en})</span>}
              <span className="occ-chip">
                {uiLang === "en"
                  ? MUSAG_DOMAIN_META[matchedMusag.domain].labelEn
                  : MUSAG_DOMAIN_META[matchedMusag.domain].labelHe}
              </span>
            </div>
            <div className="musag-detail-block">
              <div className="era-block-label">
                {uiLang === "en" ? "Plain Intuition" : "הבנה פשוטה"}
              </div>
              <p>{uiLang === "en" ? matchedMusag.plain_intuition_en : matchedMusag.plain_intuition_he}</p>
            </div>
            {(uiLang === "en" ? matchedMusag.analogy_en : matchedMusag.analogy_he) && (
              <div className="musag-detail-block">
                <div className="era-block-label">
                  {uiLang === "en" ? "Analogy" : "משל"}
                </div>
                <p>{uiLang === "en" ? matchedMusag.analogy_en : matchedMusag.analogy_he}</p>
              </div>
            )}
            <div className="musag-detail-block">
              <div className="era-block-label">
                {uiLang === "en" ? "In Shem MiShmuel" : "בשם משמואל"}
              </div>
              <p>{uiLang === "en" ? matchedMusag.sochatchov_angle_en : matchedMusag.sochatchov_angle_he}</p>
            </div>
            <div className="musag-detail-block">
              <div className="era-block-label">
                {uiLang === "en" ? "Root Sources" : "מקורות השורש"}
              </div>
              <ul className="musag-roots-list">
                {matchedMusag.root_sources.map((rs) => (
                  <li key={rs.sefaria_ref}>
                    <strong dir="rtl">{rs.display_ref_he}</strong> —{" "}
                    {uiLang === "en" ? rs.note_en : rs.note_he}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        ) : activeTab === "corpus" ? (
          <>
            {corpusGlossaryHint !== "" && (
              <p className="glossary-def" dir="rtl" style={{ margin: "0 0 0.5rem" }}>
                {corpusGlossaryHint}
              </p>
            )}
            {localMaamarHits.length > 0 && currentMaamar !== null && (
              <div className="word-lookup-section">
                <div className="word-lookup-sec-label" dir={dir}>
                  {dict.wordLookupInCurrentMaamar}
                </div>
                {localMaamarHits.slice(0, 5).map((hit) => {
                  const segLabel =
                    uiLang === "en"
                      ? `Seg. ${String(hit.segIndex)}`
                      : `אות ${intToGematria(hit.segIndex)}`;
                  const href =
                    actions.buildMaamarUrl?.(currentMaamar.maamar_id, {
                      seg: hit.segIndex,
                    }) ?? `/maamar/${currentMaamar.maamar_id}/${String(hit.segIndex)}`;
                  return (
                    <a
                      key={`loc-${String(hit.segIndex)}`}
                      className="word-lookup-hit"
                      href={href}
                      onClick={() => actions.openWordLookup?.(null)}
                    >
                      <div className="chip-meta-en" dir={dir}>
                        {segLabel}
                        {hit.stepHe !== "" ? ` · ${hit.stepHe}` : ""}
                      </div>
                      <div dir="rtl">{hit.snippetHe}</div>
                    </a>
                  );
                })}
              </div>
            )}

            <div className="word-lookup-section">
              <div className="word-lookup-sec-label" dir={dir}>
                {dict.wordLookupInCorpus}
              </div>
              {corpusIndexHits.length === 0 ? (
                <p className="word-lookup-empty" dir={dir}>
                  {dict.wordLookupNoCorpusHits}
                </p>
              ) : (
                corpusIndexHits.map((occ, idx) => {
                  const te = tocById[occ.maamar_id];
                  const secLbl =
                    te !== undefined
                      ? sectionTitleUi(
                          uiLang,
                          te.section_id ?? "",
                          te.section_title_he ?? "",
                        )
                      : occ.maamar_id;
                  const yrLbl =
                    te !== undefined
                      ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
                      : "";
                  const segLbl =
                    uiLang === "en"
                      ? `Seg. ${String(occ.seg_index)}`
                      : `אות ${intToGematria(occ.seg_index)}`;
                  const href =
                    actions.buildMaamarUrl?.(occ.maamar_id, {
                      seg: occ.seg_index,
                    }) ?? `/maamar/${occ.maamar_id}/${String(occ.seg_index)}`;
                  return (
                    <a
                      key={`${occ.maamar_id}-${String(occ.seg_index)}-${String(idx)}`}
                      className="word-lookup-hit"
                      href={href}
                      onClick={() => actions.openWordLookup?.(null)}
                    >
                      <div className="chip-meta-en" dir={dir}>
                        {secLbl} · {yrLbl} · {segLbl}
                      </div>
                      <div dir="rtl">
                        {occ.snippet_he ?? te?.header_he ?? occ.maamar_id}
                      </div>
                    </a>
                  );
                })
              )}
            </div>
          </>
        ) : lexiconLoading ? (
          <p className="word-lookup-empty" dir={dir}>
            {dict.wordLookupLoadingLexicon}
          </p>
        ) : lexiconResult?.status === "offline" ? (
          <div className="word-lookup-offline" dir={dir}>
            {dict.wordLookupOfflineHint}
          </div>
        ) : (lexiconResult?.entries.length ?? 0) === 0 ? (
          <p className="word-lookup-empty" dir={dir}>
            {dict.wordLookupNoLexiconHits}
          </p>
        ) : (
          (lexiconResult?.entries ?? []).map((entry, idx) => {
            const safeUrl = safeHttpUrl(entry.sefariaUrl);
            return (
              <div
                key={`${entry.lexiconName}-${entry.headword}-${String(idx)}`}
                className="word-lookup-lex-card"
              >
                <div className="word-lookup-lex-head" dir={dir}>
                  <strong dir="rtl">{entry.headword}</strong>
                  <span className="occ-chip">{entry.lexiconName}</span>
                </div>
                <ul className="word-lookup-defs">
                  {entry.definitions.map((defText) => (
                    <li key={`${entry.headword}-${entry.lexiconName}-${defText}`} dir="auto">
                      {defText}
                    </li>
                  ))}
                </ul>
                {safeUrl !== "" && (
                  <a
                    className="ext-link"
                    href={safeUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    dir={dir}
                  >
                    {dict.slipOpenSefariaShort} <ExternalLinkIcon size={11} />
                  </a>
                )}
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
});
