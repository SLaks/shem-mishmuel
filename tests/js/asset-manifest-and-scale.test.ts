import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import { setUrlHashesForTesting } from "../../web/hashed-fetch.ts";
import {
  ensureAssetManifestLoaded,
  fetchManifest,
  fetchToc,
  getAllDataModulePaths,
  hasDataModule,
  loadData,
  queryClient,
  setAssetManifestForTesting,
  sourcesIndexQueryOptions,
  streamPathsToOfflineCache,
} from "../../web/src/data/queries.ts";
import {
  buildVersionedDataUrl,
  formatByteSizeUi,
  isValidAssetManifestDoc,
  normalizeCorpusDataPath,
  selectOfflinePackPaths,
  sumPackBytes,
  type AssetManifestDoc,
} from "../../web/src/lib/assetManifest.ts";
import {
  lookupSourceSnippet,
  resolveSourceShardForRef,
  type SourcesManifestLookupDoc,
} from "../../web/src/lib/sourceSnippetLookup.ts";

const SAMPLE_ASSET_MANIFEST: AssetManifestDoc = {
  schema_version: "1.0.0",
  generated_at: "2026-12-23T00:00:00Z",
  total_files: 9,
  total_bytes: 5_200_000,
  files: {
    "/data/manifest.json": { sha256_8: "1111aaaa", size_bytes: 8_000 },
    "/data/toc.json": { sha256_8: "2222bbbb", size_bytes: 500_000 },
    "/data/themes.json": { sha256_8: "3333cccc", size_bytes: 70_000 },
    "/data/indexes/sources_manifest.json": { sha256_8: "4444dddd", size_bytes: 72_000 },
    "/data/indexes/sources/tanach.json": { sha256_8: "5555eeee", size_bytes: 1_500_000 },
    "/data/audits/index.json": { sha256_8: "6666ffff", size_bytes: 500 },
    "/data/audits/vayeshev.json": { sha256_8: "77770000", size_bytes: 1_049_500 },
    "/data/maamarim/vayeshev/vayeshev-5671-01.json": { sha256_8: "88881111", size_bytes: 1_000_000 },
    "/data/maamarim/miketz/miketz-5671-01.json": { sha256_8: "99992222", size_bytes: 1_000_000 },
  },
};

const SAMPLE_HTML_HASHES: Readonly<Record<string, string>> = {
  "/data/asset_manifest.json": "a55e7000",
  "/data/manifest.json": "1111aaaa",
  "/data/toc.json": "2222bbbb",
  "/data/themes.json": "3333cccc",
  "/data/indexes/sources_manifest.json": "4444dddd",
  "/data/indexes/sources/tanach.json": "5555eeee",
  "/data/audits/index.json": "6666ffff",
  "/data/audits/vayeshev.json": "77770000",
  "/data/maamarim/vayeshev/vayeshev-5671-01.json": "88881111",
  "/data/maamarim/miketz/miketz-5671-01.json": "99992222",
};

const SAMPLE_SOURCES_MANIFEST: SourcesManifestLookupDoc = {
  corpora: [
    {
      corpus_id: "tanach",
      shard_path: "data/indexes/sources/tanach.json",
      books: [
        { book_slug: "genesis", title_he: "בראשית" },
        { book_slug: "exodus", title_he: "שמות" },
      ],
    },
    {
      corpus_id: "bavli",
      shard_path: "data/indexes/sources/bavli.json",
      books: [{ book_slug: "shabbat", title_he: "שבת" }],
    },
    {
      corpus_id: "rishonim",
      shard_path: "data/indexes/sources/rishonim.json",
      books: [
        { book_slug: "rashi-on-genesis", title_he: 'רש"י על בראשית' },
        { book_slug: "mishneh-torah", title_he: "משנה תורה" },
        { book_slug: "shared-book", title_he: "ספר משותף" },
      ],
    },
    {
      corpus_id: "chassidus_acharonim",
      shard_path: "data/indexes/sources/chassidus_acharonim.json",
      books: [{ book_slug: "shared-book", title_he: "ספר משותף ב" }],
    },
  ],
};

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
  setAssetManifestForTesting(null);
  setUrlHashesForTesting(null);
  queryClient.clear();
});

describe("assetManifest pure helpers & tiered offline pack selection", () => {
  it("normalizes relative and leading-slash data paths and builds ?v=<sha8> URLs", () => {
    assert.equal(normalizeCorpusDataPath("data/toc.json"), "/data/toc.json");
    assert.equal(normalizeCorpusDataPath("///data/toc.json"), "/data/toc.json");
    assert.equal(isValidAssetManifestDoc(SAMPLE_ASSET_MANIFEST), true);
    assert.equal(isValidAssetManifestDoc({}), false);
    assert.equal(
      buildVersionedDataUrl("data/toc.json", SAMPLE_ASSET_MANIFEST),
      "/data/toc.json?v=2222bbbb",
    );
    assert.equal(
      buildVersionedDataUrl("data/unknown.json", SAMPLE_ASSET_MANIFEST),
      "/data/unknown.json",
    );
  });

  it("partitions offline paths into indexes, current section, and full packs with byte totals", () => {
    const allPaths = Object.keys(SAMPLE_ASSET_MANIFEST.files);
    const indexesOnly = selectOfflinePackPaths(allPaths, "indexes", "vayeshev");
    assert.deepEqual(indexesOnly, [
      "/data/manifest.json",
      "/data/toc.json",
      "/data/themes.json",
      "/data/indexes/sources_manifest.json",
      "/data/indexes/sources/tanach.json",
      "/data/audits/index.json",
    ]);

    const sectionPack = selectOfflinePackPaths(allPaths, "section", "vayeshev");
    assert.equal(sectionPack.includes("/data/maamarim/vayeshev/vayeshev-5671-01.json"), true);
    assert.equal(sectionPack.includes("/data/audits/vayeshev.json"), true);
    assert.equal(sectionPack.includes("/data/maamarim/miketz/miketz-5671-01.json"), false);

    const fullPack = selectOfflinePackPaths(allPaths, "full", "vayeshev");
    assert.equal(fullPack.length, allPaths.length);
    assert.equal(sumPackBytes(indexesOnly, SAMPLE_ASSET_MANIFEST), 2_150_500);
    assert.equal(formatByteSizeUi(2_150_500), "2.1 MB");
    assert.equal(formatByteSizeUi(8_000), "8 KB");
    assert.equal(formatByteSizeUi(0), "");
  });
});

describe("resolveSourceShardForRef single-category routing", () => {
  it("routes Tanach, Bavli, Rishonim, and comma-qualified refs to their exact category shard", () => {
    assert.deepEqual(resolveSourceShardForRef(SAMPLE_SOURCES_MANIFEST, "Genesis 37:2"), {
      corpusId: "tanach",
      shardPath: "data/indexes/sources/tanach.json",
    });
    assert.deepEqual(resolveSourceShardForRef(SAMPLE_SOURCES_MANIFEST, "Shabbat 21b:3"), {
      corpusId: "bavli",
      shardPath: "data/indexes/sources/bavli.json",
    });
    assert.deepEqual(resolveSourceShardForRef(SAMPLE_SOURCES_MANIFEST, "Rashi on Genesis 37:2:1"), {
      corpusId: "rishonim",
      shardPath: "data/indexes/sources/rishonim.json",
    });
    assert.deepEqual(
      resolveSourceShardForRef(
        SAMPLE_SOURCES_MANIFEST,
        "Mishneh Torah, Foundations of the Torah 1:1",
      ),
      {
        corpusId: "rishonim",
        shardPath: "data/indexes/sources/rishonim.json",
      },
    );
  });

  it("returns null for ambiguous slugs across corpora or unknown books so callers fall back cleanly", () => {
    assert.equal(resolveSourceShardForRef(SAMPLE_SOURCES_MANIFEST, "Shared Book 4:2"), null);
    assert.equal(resolveSourceShardForRef(SAMPLE_SOURCES_MANIFEST, "Unknown Work 1:1"), null);
    assert.equal(resolveSourceShardForRef(null, "Genesis 1:1"), null);
  });
});

describe("queries.ts static fetch, T=0 HTML-hashed boot, shard-assembled sources, and zero-heap offline streaming", () => {
  it("versions /data/manifest.json and /data/toc.json on T=0 from HTML hashes without fetching asset_manifest.json", async () => {
    setUrlHashesForTesting(SAMPLE_HTML_HASHES);
    const bootUrls: string[] = [];
    globalThis.fetch = (input: string | URL | Request): Promise<Response> => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      bootUrls.push(url);
      if (url === "/data/manifest.json?v=1111aaaa") {
        return Promise.resolve(new Response(JSON.stringify({ schema_version: "1.0.0" }), { status: 200 }));
      }
      if (url === "/data/toc.json?v=2222bbbb") {
        return Promise.resolve(new Response(JSON.stringify({ schema_version: "1.0.0", sections: [] }), { status: 200 }));
      }
      return Promise.resolve(new Response("Not found", { status: 404 }));
    };

    await Promise.all([fetchManifest(), fetchToc()]);
    assert.deepEqual(bootUrls, [
      "/data/manifest.json?v=1111aaaa",
      "/data/toc.json?v=2222bbbb",
    ]);
  });

  it("loads versioned static JSON, rejects missing modules, and assembles sources from shards without sources.json", async () => {
    setAssetManifestForTesting(SAMPLE_ASSET_MANIFEST);
    assert.equal(hasDataModule("data/indexes/sources_manifest.json"), true);
    assert.equal(hasDataModule("data/indexes/sources.json"), false);
    assert.equal(getAllDataModulePaths().length, 9);

    const requestedUrls: string[] = [];
    globalThis.fetch = (input: string | URL | Request): Promise<Response> => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      requestedUrls.push(url);
      if (url === "/data/indexes/sources_manifest.json?v=4444dddd") {
        return Promise.resolve(new Response(
          JSON.stringify({
            schema_version: "1.0.0",
            corpora: [
              {
                corpus_id: "tanach",
                shard_path: "data/indexes/sources/tanach.json",
                books: [{ book_slug: "genesis" }],
              },
            ],
          }),
          { status: 200 }),
        );
      }
      if (url === "/data/indexes/sources/tanach.json?v=5555eeee") {
        return Promise.resolve(new Response(
          JSON.stringify({
            schema_version: "1.0.0",
            corpora: [
              {
                corpus_id: "tanach",
                title_he: 'תנ"ך',
                order: 1,
                books: [
                  {
                    book_slug: "genesis",
                    title_he: "בראשית",
                    loci: [
                      {
                        sefaria_ref: "Genesis 37:1",
                        display_ref_he: "בראשית ל״ז:א׳",
                        canonical_snippet_he: "וַיֵּשֶׁב יַעֲקֹב",
                        appearances: [],
                      },
                    ],
                  },
                ],
              },
            ],
          }),
          { status: 200 }),
        );
      }
      return Promise.resolve(new Response("Not found", { status: 404 }));
    };

    await assert.rejects(
      () => loadData("data/indexes/sources.json"),
      /Missing data module: \/data\/indexes\/sources\.json/,
    );

    const opts = sourcesIndexQueryOptions();
    const assembled = await queryClient.query(opts);
    assert.equal(lookupSourceSnippet(assembled, "Genesis 37:1"), "וַיֵּשֶׁב יַעֲקֹב");
    assert.equal(
      requestedUrls.some((u) => u.includes("sources.json")),
      false,
    );
    assert.deepEqual(requestedUrls, [
      "/data/indexes/sources_manifest.json?v=4444dddd",
      "/data/indexes/sources/tanach.json?v=5555eeee",
    ]);
  });

  it("streams offline packs without hydrating TanStack Query heap and fetches hashed asset_manifest.json?v=<sha8>", async () => {
    setUrlHashesForTesting(SAMPLE_HTML_HASHES);
    const fetchedUrls: string[] = [];
    globalThis.fetch = (input: string | URL | Request): Promise<Response> => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      fetchedUrls.push(url);
      if (url === "/data/asset_manifest.json?v=a55e7000") {
        return Promise.resolve(new Response(JSON.stringify(SAMPLE_ASSET_MANIFEST), { status: 200 }));
      }
      return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    };

    const loaded = await ensureAssetManifestLoaded();
    assert.equal(loaded?.total_files, 9);

    const progressUpdates: [number, number][] = [];
    const res = await streamPathsToOfflineCache(
      ["/data/manifest.json", "/data/toc.json"],
      {
        concurrency: 2,
        onProgress: (d, t) => {
          progressUpdates.push([d, t]);
        },
      },
    );
    assert.equal(res.ok, true);
    assert.equal(res.cachedCount, 2);
    assert.equal(res.totalCount, 2);
    assert.equal(progressUpdates.at(-1)?.[0], 2);
    // TanStack Query cache must remain completely empty (zero heap retention!)
    assert.equal(queryClient.getQueryCache().getAll().length, 0);
    assert.equal(fetchedUrls.includes("/data/asset_manifest.json?v=a55e7000"), true);
    assert.equal(fetchedUrls.includes("/data/manifest.json?v=1111aaaa"), true);
    assert.equal(fetchedUrls.includes("/data/toc.json?v=2222bbbb"), true);
  });
});
