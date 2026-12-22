import { useQueries, useQuery } from "@tanstack/react-query";
import {
  memo,
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { matchesQuery } from "../../../search-matcher.js";
import {
  hasDataModule,
  sourcesManifestQueryOptions,
  sourcesShardQueryOptions,
} from "../../data/queries.ts";
import {
  APPEARANCE_ROLE_EN,
  CORPUS_LABELS_EN,
  formatHebrewYearDisplay,
  formatRefUi,
  getUiDir,
  getUiStrings,
  openExternalSourceLabelUi,
  sectionTitleUi,
  yearDisplayUi,
} from "../../i18n/strings.ts";
import {
  getAppBridgeActions,
  useAppSelector,
  type AppBridgeActions,
} from "../../state/appBridge.ts";
import type {
  SourceBook,
  SourceCorpus,
  SourceLocus,
  TocEntry,
  UiLang,
} from "../../types/corpus.ts";
import { safeHttpUrl } from "../../utils/format.ts";
import { handleMaamarChipClick } from "../common/chipPopupHandlers.ts";
import { LiturgyIcon } from "../common/Icons.tsx";
import { SourceLicenseBar } from "../common/SourceLicenseBar.tsx";

interface SourcesManifestEntry {
  readonly corpus_id?: string;
  readonly category?: string;
  readonly title_he: string;
  readonly order?: number;
  readonly path?: string;
  readonly shard_path?: string;
}

interface SourcesManifestPayload {
  readonly corpora?: readonly SourcesManifestEntry[];
  readonly shards?: readonly SourcesManifestEntry[] | Readonly<Record<string, SourcesManifestEntry | string>>;
}

interface SourcesShardPayload {
  readonly corpus_id?: string;
  readonly category?: string;
  readonly title_he?: string;
  readonly order?: number;
  readonly books?: readonly SourceBook[];
  readonly corpora?: readonly SourceCorpus[];
}

interface FlatSourceLocus {
  readonly key: string;
  readonly corpusId: string;
  readonly corpTitleHe: string;
  readonly bookTitleHe: string;
  readonly locus: SourceLocus;
}

interface SourceLocusCardProps {
  readonly item: FlatSourceLocus;
  readonly uiLang: UiLang;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly actions: Partial<AppBridgeActions>;
}

const SourceLocusCard = memo(function SourceLocusCard({
  item,
  uiLang,
  tocById,
  actions,
}: SourceLocusCardProps): ReactNode {
  const dir = getUiDir(uiLang);
  const { corpusId, corpTitleHe, bookTitleHe, locus } = item;

  const corpLabel =
    uiLang === "en" ? CORPUS_LABELS_EN[corpusId] ?? corpTitleHe : corpTitleHe;
  const externalUrl = safeHttpUrl(locus.source_url ?? locus.sefaria_url);
  const snippet = locus.canonical_snippet_he ?? "";

  return (
    <div className="index-card">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: "0.6rem",
          flexWrap: "wrap",
          marginBottom: "0.35rem",
        }}
      >
        <h3 dir="rtl">{formatRefUi(locus.sefaria_ref, locus.display_ref_he)}</h3>
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "0.45rem",
            flexWrap: "wrap",
          }}
        >
          <span
            className={corpusId === "liturgy" ? "category-badge-liturgy" : "occ-chip"}
            dir={dir}
          >
            {corpusId === "liturgy" && <LiturgyIcon size={13} />}
            {bookTitleHe === corpLabel || bookTitleHe === corpTitleHe ? corpLabel : `${corpLabel} · ${bookTitleHe}`}
          </span>
          {externalUrl !== "" && (
            <a
              className="sefaria-ext-link"
              href={externalUrl}
              target="_blank"
              rel="noopener noreferrer"
              dir={dir}
            >
              {openExternalSourceLabelUi(uiLang, locus.source_provider, externalUrl, true)}
            </a>
          )}
        </div>
      </div>

      {snippet !== "" && (
        <p className="glossary-def" dir="rtl">
          {snippet}
        </p>
      )}

      <SourceLicenseBar item={locus} uiLang={uiLang} compact />

      <div className="locus-chips">
        {locus.appearances.map((app, idx) => {
          const te = tocById[app.maamar_id];
          const secLbl =
            te !== undefined
              ? sectionTitleUi(
                  uiLang,
                  te.section_id ?? "",
                  te.section_title_he ?? "",
                )
              : app.section_title_he ?? app.maamar_id;
          const yrLbl =
            te !== undefined
              ? yearDisplayUi(uiLang, te.year_he ?? "", te.year_numeric)
              : formatHebrewYearDisplay(app.year_he ?? "");
          const roleLbl =
            uiLang === "en"
              ? APPEARANCE_ROLE_EN[app.role_in_maamar ?? ""] ??
                app.role_label_he ??
                ""
              : app.role_label_he ?? "";
          const href =
            actions.buildMaamarUrl?.(app.maamar_id, {
              seg: app.seg_index,
            }) ?? `/maamar/${app.maamar_id}/${String(app.seg_index)}`;
          const chipMeta = `${secLbl} · ${yrLbl}${roleLbl !== "" ? ` · ${roleLbl}` : ""}`;
          const chipLabel = app.maamar_header_he ?? te?.header_he ?? app.maamar_id;
          return (
            <a
              key={`${locus.sefaria_ref}-${app.maamar_id}-${String(app.seg_index)}-${String(idx)}`}
              className="locus-chip"
              href={href}
              aria-haspopup="dialog"
              onClick={(e) => {
                handleMaamarChipClick(e, {
                  id: `src-app:${locus.sefaria_ref}:${app.maamar_id}:${String(app.seg_index)}`,
                  maamarId: app.maamar_id,
                  labelHe: chipLabel,
                  subLabelHe: chipMeta,
                  segIndex: app.seg_index,
                  href,
                });
              }}
            >
              <div className="chip-meta-en" dir={dir}>
                {chipMeta}
              </div>
              <div dir="rtl">
                {chipLabel}
              </div>
            </a>
          );
        })}
      </div>
    </div>
  );
});

interface ProgressiveSourcesListProps {
  readonly items: readonly FlatSourceLocus[];
  readonly uiLang: UiLang;
  readonly tocById: Readonly<Record<string, TocEntry>>;
  readonly actions: Partial<AppBridgeActions>;
}

const ProgressiveSourcesList = memo(function ProgressiveSourcesList({
  items,
  uiLang,
  tocById,
  actions,
}: ProgressiveSourcesListProps): ReactNode {
  const [visibleCount, setVisibleCount] = useState(80);
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const hasMore = visibleCount < items.length;
  const dir = getUiDir(uiLang);

  useEffect(() => {
    if (!hasMore || typeof IntersectionObserver !== "function") return;
    const el = sentinelRef.current;
    if (el === null) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisibleCount((prev) => Math.min(items.length, prev + 100));
        }
      },
      { rootMargin: "800px" },
    );
    obs.observe(el);
    return () => {
      obs.disconnect();
    };
  }, [hasMore, items.length]);

  const visibleItems = items.slice(0, visibleCount);

  return (
    <>
      {visibleItems.map((item) => (
        <SourceLocusCard
          key={item.key}
          item={item}
          uiLang={uiLang}
          tocById={tocById}
          actions={actions}
        />
      ))}
      {hasMore && (
        <div
          ref={sentinelRef}
          dir={dir}
          style={{ textAlign: "center", padding: "0.75rem 0" }}
        >
          <button
            type="button"
            className="subtle-btn"
            onClick={() => {
              setVisibleCount((prev) => Math.min(items.length, prev + 100));
            }}
          >
            {uiLang === "en"
              ? `Show more (${String(items.length - visibleCount)} remaining)`
              : `הצג עוד (${String(items.length - visibleCount)} נוספים)`}
          </button>
        </div>
      )}
    </>
  );
});

export const SourcesView = memo(function SourcesView(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const manifest = useAppSelector((s) => s.manifest);
  const legacySources = useAppSelector((s) => s.sources);
  const tocById = useAppSelector((s) => s.tocById);
  const sourceCorpusFilter = useAppSelector((s) => s.sourceCorpusFilter);
  const sourceQuery = useAppSelector((s) => s.sourceQuery);

  const deferredQuery = useDeferredValue(sourceQuery);
  const actions = getAppBridgeActions();
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const q = deferredQuery.trim().toLowerCase();

  const sourcesManifestPath =
    manifest?.entrypoints.sources_manifest ?? "data/indexes/sources_manifest.json";
  const shardPattern =
    manifest?.entrypoints.sources_shard_pattern ?? "data/indexes/sources/{category}.json";
  const useShardedSources = hasDataModule(sourcesManifestPath);

  const { data: sourcesManifestDoc, isLoading: manifestLoading } = useQuery({
    ...sourcesManifestQueryOptions<SourcesManifestPayload>(sourcesManifestPath),
    enabled: useShardedSources,
  });

  const manifestCorpora = useMemo(() => {
    if (!useShardedSources || sourcesManifestDoc === undefined) return [];
    const shardsField = sourcesManifestDoc.shards;
    const rawList: readonly SourcesManifestEntry[] =
      sourcesManifestDoc.corpora ??
      (Array.isArray(shardsField)
        ? (shardsField as readonly SourcesManifestEntry[])
        : shardsField !== undefined
          ? Object.entries(
              shardsField as Readonly<Record<string, SourcesManifestEntry | string>>,
            ).map(([k, val]) =>
              typeof val === "string"
                ? { corpus_id: k, title_he: k, path: val }
                : { corpus_id: k, ...val },
            )
          : []);
    return rawList
      .map((entry, idx) => {
        const cid = entry.corpus_id ?? entry.category ?? "";
        const path =
          entry.path ??
          entry.shard_path ??
          shardPattern.replace("{category}", cid);
        return {
          corpus_id: cid,
          title_he: entry.title_he,
          order: entry.order ?? idx + 1,
          path,
        };
      })
      .filter((e) => e.corpus_id !== "" && hasDataModule(e.path));
  }, [shardPattern, sourcesManifestDoc, useShardedSources]);

  const activeShardSpecs = useMemo(() => {
    if (!useShardedSources) return [];
    if (
      sourceCorpusFilter !== "all" &&
      manifestCorpora.some((c) => c.corpus_id === sourceCorpusFilter)
    ) {
      return manifestCorpora.filter((c) => c.corpus_id === sourceCorpusFilter);
    }
    return manifestCorpora;
  }, [manifestCorpora, sourceCorpusFilter, useShardedSources]);

  const shardQueries = useQueries({
    queries: activeShardSpecs.map((spec) =>
      sourcesShardQueryOptions<SourcesShardPayload>(spec.corpus_id, spec.path),
    ),
    combine: (results) => ({
      data: results.map((r) => r.data),
      isAllLoading: results.every((r) => r.isLoading),
    }),
  });

  const resolvedCorpora = useMemo<readonly SourceCorpus[]>(() => {
    if (!useShardedSources) return legacySources?.corpora ?? [];
    const out: SourceCorpus[] = [];
    for (let i = 0; i < activeShardSpecs.length; i += 1) {
      const spec = activeShardSpecs[i];
      const doc = shardQueries.data[i];
      if (spec === undefined || doc === undefined) continue;
      if (doc.corpora !== undefined) {
        out.push(...doc.corpora);
      } else if (doc.books !== undefined) {
        out.push({
          corpus_id: doc.corpus_id ?? doc.category ?? spec.corpus_id,
          title_he: doc.title_he ?? spec.title_he,
          order: doc.order ?? spec.order,
          books: doc.books,
        });
      }
    }
    return out;
  }, [activeShardSpecs, legacySources?.corpora, shardQueries.data, useShardedSources]);

  const pillCorpora = useMemo(() => {
    if (useShardedSources) return manifestCorpora;
    return (legacySources?.corpora ?? []).map((c) => ({
      corpus_id: c.corpus_id,
      title_he: c.title_he,
    }));
  }, [legacySources?.corpora, manifestCorpora, useShardedSources]);

  const isLoadingSources = useShardedSources
    ? manifestLoading ||
      (activeShardSpecs.length > 0 && shardQueries.isAllLoading)
    : legacySources === null;

  const flatLoci = useMemo<readonly FlatSourceLocus[]>(() => {
    if (resolvedCorpora.length === 0) return [];
    const list: FlatSourceLocus[] = [];
    for (const corp of resolvedCorpora) {
      for (const book of corp.books) {
        for (const locus of book.loci) {
          list.push({
            key: `${corp.corpus_id}-${book.book_slug}-${locus.sefaria_ref}`,
            corpusId: corp.corpus_id,
            corpTitleHe: corp.title_he,
            bookTitleHe: book.title_he,
            locus,
          });
        }
      }
    }
    return list;
  }, [resolvedCorpora]);

  const filteredLoci = useMemo<readonly FlatSourceLocus[]>(() => {
    if (flatLoci.length === 0) return [];
    return flatLoci.filter((item) => {
      if (
        sourceCorpusFilter !== "all" &&
        item.corpusId !== sourceCorpusFilter
      ) {
        return false;
      }
      if (q === "") return true;
      return matchesQuery(
        [
          item.bookTitleHe,
          item.locus.display_ref_he ?? "",
          item.locus.sefaria_ref,
          item.locus.canonical_snippet_he ?? "",
        ],
        q,
        { domain: "sefer" },
      );
    });
  }, [flatLoci, sourceCorpusFilter, q]);

  return (
    <>
      <header className="index-hero" dir={dir}>
        <h2 dir={dir}>{dict.sourcesHeroTitle}</h2>
        <p dir={dir}>{dict.sourcesHeroSub}</p>
        <div id="source-corpus-pills" className="filter-pills" dir={dir}>
          <a
            className={`pill-filter${sourceCorpusFilter === "all" ? " active" : ""}`}
            data-corp="all"
            href={actions.buildSourcesUrl?.("all", sourceQuery) ?? "/sources"}
            aria-current={sourceCorpusFilter === "all" ? "page" : undefined}
            dir={dir}
          >
            {dict.allSourcesPill}
          </a>
          {pillCorpora.map((corp) => {
            const active = sourceCorpusFilter === corp.corpus_id;
            const label =
              uiLang === "en"
                ? CORPUS_LABELS_EN[corp.corpus_id] ?? corp.title_he
                : corp.title_he;
            return (
              <a
                key={corp.corpus_id}
                className={`pill-filter${active ? " active" : ""}`}
                data-corp={corp.corpus_id}
                href={
                  actions.buildSourcesUrl?.(corp.corpus_id, sourceQuery) ??
                  `/sources/${corp.corpus_id}`
                }
                aria-current={active ? "page" : undefined}
                dir={dir}
              >
                {corp.corpus_id === "liturgy" && (
                  <LiturgyIcon size={13} className="liturgy-pill-icon" />
                )}
                {label}
              </a>
            );
          })}
        </div>
        <input
          type="search"
          id="source-search"
          className="wide-search"
          placeholder={dict.sourceSearchPlaceholder}
          dir={dir}
          value={sourceQuery}
          onChange={(e) => actions.setSourceQuery?.(e.target.value, false)}
          onBlur={(e) => actions.setSourceQuery?.(e.target.value, true)}
        />
      </header>
      <div id="sources-content" className="index-results-area">
        {isLoadingSources ? (
          <div className="loading-state" dir={dir}>
            {dict.loadingCorpus}
          </div>
        ) : filteredLoci.length > 0 ? (
          <ProgressiveSourcesList
            key={`${sourceCorpusFilter}\0${q}`}
            items={filteredLoci}
            uiLang={uiLang}
            tocById={tocById}
            actions={actions}
          />
        ) : (
          <p dir={dir} style={{ textAlign: "center", color: "var(--ink-muted)" }}>
            {dict.noSourcesFound}
          </p>
        )}
      </div>
    </>
  );
});
