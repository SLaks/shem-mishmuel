/**
 * Declarative registry of all non-Vite-bundled same-origin URLs served by the application,
 * plus deterministic `<script id="sm-url-hashes" type="application/json">` serialization,
 * parsing, and build-time two-way coverage validation.
 *
 * Every same-origin `fetch()` call (via `hashedFetch()` in `web/hashed-fetch.ts`) and every
 * non-Vite-bundled static asset referenced by `index.html`, `site.webmanifest`, or Service
 * Worker registration MUST match an entry in this registry and have a build-time 8-hex-char
 * SHA-256 content hash (`?v=<sha256_8>`) embedded in the HTML document.
 */

export const URL_HASH_SCRIPT_ID = "sm-url-hashes";

export const SHA256_8_PATTERN = /^[0-9a-f]{8}$/;

/**
 * GitHub Pages control files in `public/` that are consumed by Pages hosting infrastructure
 * rather than fetched by browser clients.
 */
export const NON_WEB_PUBLIC_FILES: ReadonlySet<string> = new Set([
  "/CNAME",
  "/.nojekyll",
]);

/**
 * Fixed non-Vite-bundled URLs that MUST exist in every dev/production build and carry
 * a build-time content hash in `<script id="sm-url-hashes" type="application/json">`.
 */
export const REGISTERED_STATIC_URLS = {
  // Public static assets & icons (`public/**`)
  faviconSvg: "/favicon.svg",
  faviconIco: "/favicon.ico",
  appleTouchIcon: "/icons/apple-touch-icon.png",
  icon192: "/icons/icon-192.png",
  icon512: "/icons/icon-512.png",
  iconMaskable512: "/icons/icon-maskable-512.png",
  siteWebmanifest: "/site.webmanifest",
  sblHebrewFont: "/fonts/SBL_Hbrw.ttf",

  // Compiled Service Worker (`web/sw/sw.ts` -> `/sw.js`)
  serviceWorker: "/sw.js",

  // Core corpus metadata & manifest entrypoints (`dist/data/*.json`)
  assetManifest: "/data/asset_manifest.json",
  corpusManifest: "/data/manifest.json",
  toc: "/data/toc.json",
  themes: "/data/themes.json",
  unresolvedSources: "/data/unresolved_sources.json",
  auditsIndex: "/data/audits/index.json",

  // Primary reader & study-hub indexes (`dist/data/indexes/*.json`)
  biureiMusagim: "/data/indexes/biurei_musagim.json",
  collectiveMotifs: "/data/indexes/collective_motifs.json",
  concordanceTerms: "/data/indexes/concordance_terms.json",
  crossYearMatrix: "/data/indexes/cross_year_matrix.json",
  eraAndLineage: "/data/indexes/era_and_lineage.json",
  graph: "/data/indexes/graph.json",
  graphTopology: "/data/indexes/graph_topology.json",
  kushyaIndex: "/data/indexes/kushya_index.json",
  sourcesManifest: "/data/indexes/sources_manifest.json",
  topics: "/data/indexes/topics.json",
} as const;

export type RegisteredStaticUrlKey = keyof typeof REGISTERED_STATIC_URLS;
export type RegisteredStaticUrlPath =
  (typeof REGISTERED_STATIC_URLS)[RegisteredStaticUrlKey];

export const REQUIRED_REGISTERED_STATIC_URL_SET: ReadonlySet<string> = new Set(
  Object.values(REGISTERED_STATIC_URLS),
);

/**
 * Parameterized URL pattern descriptors for sharded corpus data & future scale-budget
 * sub-shards (`maamarim`, `audits`, `indexes/sources`, `indexes/graph_details`, and
 * scale-ratchet sub-directories defined in `scripts/smlib/scale_budgets.py`).
 */
export interface RegisteredUrlPatternRule {
  readonly id: string;
  readonly description: string;
  readonly pattern: RegExp;
}

export const REGISTERED_DYNAMIC_URL_PATTERNS: readonly RegisteredUrlPatternRule[] = [
  {
    id: "maamar_shard",
    description: "Per-discourse corpus JSON shard (/data/maamarim/<section>/<maamar>.json)",
    pattern: /^\/data\/maamarim\/[a-z0-9_-]+\/[a-z0-9_-]+\.json$/,
  },
  {
    id: "audit_shard",
    description: "Per-section or global audit shard (/data/audits/<shard>.json)",
    pattern: /^\/data\/audits\/[a-z0-9_-]+\.json$/,
  },
  {
    id: "sources_category_shard",
    description: "Per-category canonical source excerpt shard (/data/indexes/sources/<category>.json)",
    pattern: /^\/data\/indexes\/sources\/[a-z0-9_-]+\.json$/,
  },
  {
    id: "graph_details_shard",
    description: "Per-section graph detail shard (/data/indexes/graph_details/<section>.json)",
    pattern: /^\/data\/indexes\/graph_details\/[a-z0-9_-]+\.json$/,
  },
  {
    id: "index_json_or_subshard",
    description: "Optional or scale-ratchet sharded index JSON (/data/indexes/[<subdir>/]<name>.json)",
    pattern: /^\/data\/indexes\/(?:[a-z0-9_-]+\/)?[a-z0-9_-]+\.json$/,
  },
];

/**
 * Paths explicitly banned from browser delivery (monolithic `sources.json` is superseded by
 * `sources_manifest.json` + `data/indexes/sources/*.json`).
 */
export const BANNED_NON_BUNDLED_URLS: ReadonlySet<string> = new Set([
  "/data/indexes/sources.json",
  "/data/gold_overrides.json",
]);

/**
 * Normalize a relative or rooted same-origin path (`"data/toc.json"` or `"/data/toc.json"`)
 * into a clean leading-slash pathname without query string or hash fragment.
 */
export function normalizeNonBundledPathname(rawPath: string): string {
  const trimmed = rawPath.trim();
  if (trimmed === "") {
    throw new Error("Non-bundled URL path cannot be empty.");
  }
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed) || trimmed.startsWith("//")) {
    throw new Error(
      `Expected same-origin pathname rather than external/full URL: ${trimmed}`,
    );
  }
  const withoutHash = trimmed.split("#", 1)[0] ?? "";
  const withoutQuery = withoutHash.split("?", 1)[0] ?? "";
  const collapsed = withoutQuery.replace(/^\/+/, "");
  if (collapsed === "" || collapsed.includes("..")) {
    throw new Error(`Invalid non-bundled URL path: ${rawPath}`);
  }
  return `/${collapsed}`;
}

/**
 * Return true iff `pathname` is registered as an allowed non-Vite-bundled URL
 * (either a fixed `REGISTERED_STATIC_URLS` path or a `REGISTERED_DYNAMIC_URL_PATTERNS` rule)
 * and is not in `BANNED_NON_BUNDLED_URLS`.
 */
export function isRegisteredNonBundledUrl(pathname: string): boolean {
  if (!pathname.startsWith("/") || pathname.includes("?") || pathname.includes("#")) {
    return false;
  }
  if (BANNED_NON_BUNDLED_URLS.has(pathname)) {
    return false;
  }
  if (REQUIRED_REGISTERED_STATIC_URL_SET.has(pathname)) {
    return true;
  }
  return REGISTERED_DYNAMIC_URL_PATTERNS.some((rule) => rule.pattern.test(pathname));
}

export function isValidSha256Hex8(value: unknown): value is string {
  return typeof value === "string" && SHA256_8_PATTERN.test(value);
}

/**
 * Build a versioned URL `"/path?v=<sha256_8>"` from a normalized pathname and 8-char hash.
 */
export function formatVersionedUrl(pathname: string, sha256_8: string): string {
  if (!SHA256_8_PATTERN.test(sha256_8)) {
    throw new Error(`Invalid sha256_8 hash "${sha256_8}" for ${pathname}`);
  }
  return `${pathname}?v=${sha256_8}`;
}

/**
 * Serialize a flat `{ "/path/file.ext": "a1b2c3d4" }` map into compact directory-grouped JSON
 * (`{ "/path/": { "file.ext": "a1b2c3d4" } }`) for `<script id="sm-url-hashes" type="application/json">`.
 * Directory grouping cuts repeated `"/data/maamarim/<section>/"` prefix bytes by ~45% in raw HTML.
 */
export function serializeGroupedUrlHashMap(
  flatHashes: Readonly<Record<string, string>>,
): string {
  const grouped: Record<string, Record<string, string>> = {};
  const sortedPaths = Object.keys(flatHashes).sort();
  for (const fullPath of sortedPaths) {
    const hash = flatHashes[fullPath];
    if (hash === undefined || !isValidSha256Hex8(hash)) {
      throw new Error(`Cannot serialize invalid sha256_8 for "${fullPath}": ${String(hash)}`);
    }
    const lastSlash = fullPath.lastIndexOf("/");
    if (lastSlash < 0 || lastSlash === fullPath.length - 1) {
      throw new Error(`Invalid pathname in URL hash map: "${fullPath}"`);
    }
    const dirPrefix = fullPath.slice(0, lastSlash + 1);
    const fileName = fullPath.slice(lastSlash + 1);
    let bucket = grouped[dirPrefix];
    if (bucket === undefined) {
      bucket = {};
      grouped[dirPrefix] = bucket;
    }
    bucket[fileName] = hash;
  }
  // Escape `</` defensively so JSON inside `<script type="application/json">` can never close the tag
  return JSON.stringify(grouped).replace(/<\//g, "<\\/");
}

/**
 * Parse `<script id="sm-url-hashes" type="application/json">` text content into a flat
 * `Readonly<Record<string, string>>` pathname -> `sha256_8` dictionary.
 * Accepts both the compact directory-grouped format emitted at build time and flat maps in tests.
 */
export function parseUrlHashMapJson(rawJson: string): Readonly<Record<string, string>> {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawJson);
  } catch (err: unknown) {
    throw new Error("Failed to parse embedded #sm-url-hashes JSON.", { cause: err });
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("Embedded #sm-url-hashes payload must be a JSON object.");
  }

  const out: Record<string, string> = {};
  for (const [key, val] of Object.entries(parsed as Record<string, unknown>)) {
    if (!key.startsWith("/")) {
      throw new Error(`Invalid key in #sm-url-hashes (must start with '/'): "${key}"`);
    }
    if (typeof val === "string") {
      if (!SHA256_8_PATTERN.test(val)) {
        throw new Error(`Invalid sha256_8 "${val}" for "${key}" in #sm-url-hashes.`);
      }
      out[key] = val;
      continue;
    }
    if (
      key.endsWith("/") &&
      typeof val === "object" &&
      val !== null &&
      !Array.isArray(val)
    ) {
      for (const [fileName, childHash] of Object.entries(val as Record<string, unknown>)) {
        if (fileName === "" || fileName.includes("/")) {
          throw new Error(
            `Invalid grouped filename "${fileName}" under "${key}" in #sm-url-hashes.`,
          );
        }
        if (!isValidSha256Hex8(childHash)) {
          throw new Error(
            `Invalid sha256_8 "${String(childHash)}" for "${key}${fileName}" in #sm-url-hashes.`,
          );
        }
        out[`${key}${fileName}`] = childHash;
      }
      continue;
    }
    throw new Error(`Malformed entry for "${key}" in #sm-url-hashes.`);
  }
  return out;
}

/**
 * Validate two-way completeness between a build/dev URL hash map and `web/hashed-url-registry.ts`:
 *  1. Every fixed URL in `REGISTERED_STATIC_URLS` is present with a valid 8-hex-char hash.
 *  2. Every URL in `flatHashes` is registered in `isRegisteredNonBundledUrl()` (blocking unregistered files
 *     or banned monolithic files like `/data/indexes/sources.json`).
 */
export function assertUrlHashMapMatchesRegistry(
  flatHashes: Readonly<Record<string, string>>,
  options?: { readonly requireServiceWorker?: boolean },
): void {
  const requireSw = options?.requireServiceWorker ?? true;

  for (const reqUrl of REQUIRED_REGISTERED_STATIC_URL_SET) {
    if (!requireSw && reqUrl === REGISTERED_STATIC_URLS.serviceWorker) {
      continue;
    }
    const hash = flatHashes[reqUrl];
    if (!isValidSha256Hex8(hash)) {
      throw new Error(
        `[url-hash-registry] Required registered static URL "${reqUrl}" is missing a valid sha256_8 hash (got ${String(hash)}).`,
      );
    }
  }

  for (const [pathname, hash] of Object.entries(flatHashes)) {
    if (!SHA256_8_PATTERN.test(hash)) {
      throw new Error(
        `[url-hash-registry] URL "${pathname}" has invalid sha256_8 hash "${hash}".`,
      );
    }
    if (!isRegisteredNonBundledUrl(pathname)) {
      throw new Error(
        `[url-hash-registry] Emitted non-bundled file "${pathname}" is not registered in web/hashed-url-registry.ts.`,
      );
    }
  }
}

const HTML_HASHABLE_STATIC_ATTR_URLS: readonly string[] = [
  REGISTERED_STATIC_URLS.faviconSvg,
  REGISTERED_STATIC_URLS.faviconIco,
  REGISTERED_STATIC_URLS.appleTouchIcon,
  REGISTERED_STATIC_URLS.siteWebmanifest,
  REGISTERED_STATIC_URLS.sblHebrewFont,
  REGISTERED_STATIC_URLS.icon192,
  REGISTERED_STATIC_URLS.icon512,
  REGISTERED_STATIC_URLS.iconMaskable512,
];

function escapeRegExp(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Stamp `?v=<sha256_8>` onto non-Vite-bundled static asset attributes in an HTML document
 * and embed (or replace) `<script id="sm-url-hashes" type="application/json">...</script>`
 * inside `<head>`.
 */
export function injectUrlHashesIntoHtml(
  html: string,
  flatHashes: Readonly<Record<string, string>>,
): string {
  let out = html;

  for (const assetPath of HTML_HASHABLE_STATIC_ATTR_URLS) {
    const hash = flatHashes[assetPath];
    if (hash === undefined) continue;
    const versioned = formatVersionedUrl(assetPath, hash);
    // Match `href="/path"`, `href="/path?v=..."`, and canonical `https://shem-mishmuel.slaks.net/path` in og:image
    const attrRe = new RegExp(
      `((?:href|content)=["'](?:https://shem-mishmuel\\.slaks\\.net)?)${escapeRegExp(assetPath)}(?:\\?v=[0-9a-f]{8})?(["'])`,
      "g",
    );
    out = out.replace(attrRe, `$1${versioned}$2`);
  }

  const serializedJson = serializeGroupedUrlHashMap(flatHashes);
  const scriptTag = `  <script id="${URL_HASH_SCRIPT_ID}" type="application/json">${serializedJson}</script>`;

  const existingScriptRe = new RegExp(
    `[ \\t]*<script\\b[^>]*\\bid=["']${escapeRegExp(URL_HASH_SCRIPT_ID)}["'][^>]*>[\\s\\S]*?<\\/script>\\r?\\n?`,
    "g",
  );
  out = out.replace(existingScriptRe, "");

  const headCloseIdx = out.indexOf("</head>");
  if (headCloseIdx === -1) {
    throw new Error("Cannot inject #sm-url-hashes into HTML without a closing </head> tag.");
  }
  return `${out.slice(0, headCloseIdx)}${scriptTag}\n${out.slice(headCloseIdx)}`;
}
