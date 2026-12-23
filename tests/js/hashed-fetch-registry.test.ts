import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import {
  externalOriginFetch,
  getEmbeddedDataUrlPaths,
  getEmbeddedUrlHashMap,
  hasEmbeddedUrlHash,
  hashedFetch,
  resolveHashedUrl,
  setUrlHashesForTesting,
  viteBundledAssetFetch,
} from "../../web/hashed-fetch.ts";
import {
  assertUrlHashMapMatchesRegistry,
  injectUrlHashesIntoHtml,
  isRegisteredNonBundledUrl,
  normalizeNonBundledPathname,
  parseUrlHashMapJson,
  REGISTERED_STATIC_URLS,
  serializeGroupedUrlHashMap,
  URL_HASH_SCRIPT_ID,
} from "../../web/hashed-url-registry.ts";

function buildCompleteSampleHashMap(): Record<string, string> {
  const out: Record<string, string> = {};
  let idx = 1;
  for (const staticPath of Object.values(REGISTERED_STATIC_URLS)) {
    out[staticPath] = idx.toString(16).padStart(8, "0");
    idx += 1;
  }
  out["/data/maamarim/vayeshev/vayeshev-5671-01.json"] = "abcdef01";
  out["/data/indexes/sources/tanach.json"] = "abcdef02";
  out["/data/indexes/graph_details/vayeshev.json"] = "abcdef03";
  out["/data/audits/vayeshev.json"] = "abcdef04";
  return out;
}

const originalFetch = globalThis.fetch;
const originalDocumentDesc = Object.getOwnPropertyDescriptor(globalThis, "document");

function installMockDomWithHashScript(rawScriptJson: string | null): void {
  const mockDoc = {
    getElementById(id: string): { readonly textContent: string } | null {
      if (id === URL_HASH_SCRIPT_ID && rawScriptJson !== null) {
        return { textContent: rawScriptJson };
      }
      return null;
    },
  };
  Object.defineProperty(globalThis, "document", {
    value: mockDoc,
    configurable: true,
    writable: true,
  });
}

afterEach(() => {
  globalThis.fetch = originalFetch;
  setUrlHashesForTesting(null);
  if (originalDocumentDesc !== undefined) {
    Object.defineProperty(globalThis, "document", originalDocumentDesc);
  } else {
    Reflect.deleteProperty(globalThis, "document");
  }
});

describe("web/hashed-url-registry.ts declarative registry & HTML hash injector", () => {
  it("normalizes same-origin paths, accepts registered static and dynamic URLs, and rejects unregistered or banned paths", () => {
    assert.equal(normalizeNonBundledPathname("data/toc.json"), "/data/toc.json");
    assert.equal(normalizeNonBundledPathname("/sw.js?v=12345678#top"), "/sw.js");
    assert.throws(() => normalizeNonBundledPathname(""), /cannot be empty/);
    assert.throws(
      () => normalizeNonBundledPathname("https://www.sefaria.org/api/words/x"),
      /Expected same-origin pathname/,
    );
    assert.throws(() => normalizeNonBundledPathname("/data/../secret.json"), /Invalid non-bundled/);

    for (const staticUrl of Object.values(REGISTERED_STATIC_URLS)) {
      assert.equal(
        isRegisteredNonBundledUrl(staticUrl),
        true,
        `Expected ${staticUrl} to be registered`,
      );
    }
    assert.equal(
      isRegisteredNonBundledUrl("/data/maamarim/vayeshev/vayeshev-5671-01.json"),
      true,
    );
    assert.equal(isRegisteredNonBundledUrl("/data/indexes/sources/tanach.json"), true);
    assert.equal(isRegisteredNonBundledUrl("/data/indexes/search/manifest.json"), true);
    // Monolithic sources.json is explicitly banned
    assert.equal(isRegisteredNonBundledUrl("/data/indexes/sources.json"), false);
    // Unregistered arbitrary public or root files are rejected
    assert.equal(isRegisteredNonBundledUrl("/unregistered-asset.png"), false);
    assert.equal(isRegisteredNonBundledUrl("/data/toc.json?v=1111aaaa"), false);
  });

  it("round-trips directory-grouped and flat #sm-url-hashes JSON maps and validates two-way registry coverage", () => {
    const sample = buildCompleteSampleHashMap();
    assert.doesNotThrow(() => {
      assertUrlHashMapMatchesRegistry(sample);
    });

    const serialized = serializeGroupedUrlHashMap(sample);
    assert.equal(serialized.includes("</"), false);
    const parsed = parseUrlHashMapJson(serialized);
    assert.deepEqual(parsed, sample);

    // Missing a required static URL throws
    const missingSw = { ...sample };
    Reflect.deleteProperty(missingSw, REGISTERED_STATIC_URLS.serviceWorker);
    assert.throws(
      () => {
        assertUrlHashMapMatchesRegistry(missingSw);
      },
      /Required registered static URL "\/sw\.js" is missing/,
    );

    // Emitting an unregistered file throws
    assert.throws(
      () => {
        assertUrlHashMapMatchesRegistry({
          ...sample,
          "/rogue-unregistered.png": "deadbeef",
        });
      },
      /Emitted non-bundled file "\/rogue-unregistered\.png" is not registered/,
    );
  });

  it("stamps ?v=<sha8> onto non-Vite-bundled HTML link/meta tags idempotently and embeds #sm-url-hashes", () => {
    const sample = buildCompleteSampleHashMap();
    const rawHtml = [
      "<!DOCTYPE html>",
      "<html>",
      "<head>",
      '  <meta property="og:image" content="https://shem-mishmuel.slaks.net/icons/icon-512.png" />',
      '  <link rel="icon" href="/favicon.svg" type="image/svg+xml" />',
      '  <link rel="icon" href="/favicon.ico" sizes="32x32" />',
      '  <link rel="apple-touch-icon" sizes="180x180" href="/icons/apple-touch-icon.png" />',
      '  <link rel="manifest" href="/site.webmanifest" />',
      '  <link rel="preload" href="/fonts/SBL_Hbrw.ttf" as="font" type="font/ttf" crossorigin />',
      '  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Heebo" />',
      '  <link rel="stylesheet" crossorigin href="/assets/main-CEd3wyOF.css" />',
      "</head>",
      "<body></body>",
      "</html>",
    ].join("\n");

    const stampedOnce = injectUrlHashesIntoHtml(rawHtml, sample);
    const stampedTwice = injectUrlHashesIntoHtml(stampedOnce, sample);
    assert.equal(stampedTwice, stampedOnce);

    assert.equal(
      stampedOnce.includes(
        `href="/favicon.svg?v=${String(sample[REGISTERED_STATIC_URLS.faviconSvg])}"`,
      ),
      true,
    );
    assert.equal(
      stampedOnce.includes(
        `href="/fonts/SBL_Hbrw.ttf?v=${String(sample[REGISTERED_STATIC_URLS.sblHebrewFont])}"`,
      ),
      true,
    );
    assert.equal(
      stampedOnce.includes(
        `href="/site.webmanifest?v=${String(sample[REGISTERED_STATIC_URLS.siteWebmanifest])}"`,
      ),
      true,
    );
    assert.equal(
      stampedOnce.includes(
        `content="https://shem-mishmuel.slaks.net/icons/icon-512.png?v=${String(sample[REGISTERED_STATIC_URLS.icon512])}"`,
      ),
      true,
    );
    // Vite-fingerprinted /assets/ and external Google Fonts stay untouched
    assert.equal(stampedOnce.includes('href="/assets/main-CEd3wyOF.css"'), true);
    assert.equal(
      stampedOnce.includes('href="https://fonts.googleapis.com/css2?family=Heebo"'),
      true,
    );
  });
});

describe("web/hashed-fetch.ts runtime DOM lookup & fetch gateway enforcement", () => {
  it("looks up hashes directly from <script id='sm-url-hashes'> in the HTML DOM and appends ?v=<sha8> on hashedFetch()", async () => {
    const sample = buildCompleteSampleHashMap();
    installMockDomWithHashScript(serializeGroupedUrlHashMap(sample));

    const mapFromDom = getEmbeddedUrlHashMap();
    assert.equal(
      mapFromDom["/data/maamarim/vayeshev/vayeshev-5671-01.json"],
      "abcdef01",
    );
    assert.equal(hasEmbeddedUrlHash("data/toc.json"), true);
    assert.equal(hasEmbeddedUrlHash("data/indexes/sources.json"), false);
    assert.equal(
      getEmbeddedDataUrlPaths().includes("/data/asset_manifest.json"),
      false,
    );
    assert.equal(
      getEmbeddedDataUrlPaths().includes("/data/maamarim/vayeshev/vayeshev-5671-01.json"),
      true,
    );

    const seenUrls: string[] = [];
    globalThis.fetch = (input: string | URL | Request): Promise<Response> => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      seenUrls.push(url);
      return Promise.resolve(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    };

    await hashedFetch("data/manifest.json");
    await hashedFetch("/data/asset_manifest.json");
    await hashedFetch("/data/maamarim/vayeshev/vayeshev-5671-01.json");

    assert.deepEqual(seenUrls, [
      `/data/manifest.json?v=${String(sample[REGISTERED_STATIC_URLS.corpusManifest])}`,
      `/data/asset_manifest.json?v=${String(sample[REGISTERED_STATIC_URLS.assetManifest])}`,
      "/data/maamarim/vayeshev/vayeshev-5671-01.json?v=abcdef01",
    ]);
  });

  it("throws hard errors when #sm-url-hashes is absent, a URL is unregistered, or a registered URL lacks a build-time hash", async () => {
    installMockDomWithHashScript(null);
    assert.throws(
      () => resolveHashedUrl("/data/manifest.json"),
      /Missing <script id="sm-url-hashes"/,
    );

    installMockDomWithHashScript(
      serializeGroupedUrlHashMap({
        "/data/manifest.json": "1234abcd",
      }),
    );
    await assert.rejects(
      () => hashedFetch("/unregistered/secret.json"),
      /Unregistered non-bundled URL/,
    );
    await assert.rejects(
      () => hashedFetch("/data/indexes/sources.json"),
      /Unregistered non-bundled URL/,
    );
    await assert.rejects(
      () => hashedFetch("/data/toc.json"),
      /Missing build-time content hash for "\/data\/toc\.json"/,
    );
  });

  it("restricts viteBundledAssetFetch to fingerprinted /assets/* chunks and externalOriginFetch to allowlisted external HTTPS APIs", async () => {
    const seenUrls: string[] = [];
    globalThis.fetch = (input: string | URL | Request): Promise<Response> => {
      const url =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      seenUrls.push(url);
      return Promise.resolve(new Response("{}", { status: 200 }));
    };

    await viteBundledAssetFetch("/assets/main-BgOW1Ryq.js");
    await externalOriginFetch("https://www.sefaria.org/api/words/%D7%A9%D7%91%D7%AA");
    assert.deepEqual(seenUrls, [
      "/assets/main-BgOW1Ryq.js",
      "https://www.sefaria.org/api/words/%D7%A9%D7%91%D7%AA",
    ]);

    await assert.rejects(
      () => viteBundledAssetFetch("/assets/unhashed.js"),
      /Refusing unhashed asset fetch/,
    );
    await assert.rejects(
      () => externalOriginFetch("/data/toc.json"),
      /requires an explicit https:\/\/ URL/,
    );
    await assert.rejects(
      () => externalOriginFetch("http://www.sefaria.org/api/words/x"),
      /requires an explicit https:\/\/ URL/,
    );
    await assert.rejects(
      () => externalOriginFetch("https://untrusted.example.com/api"),
      /is not in ALLOWED_EXTERNAL_FETCH_ORIGINS/,
    );
  });
});
