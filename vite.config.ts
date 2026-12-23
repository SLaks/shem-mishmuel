import fs from "node:fs";
import path from "node:path";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig, transformWithEsbuild } from "vite";
import {
  assertDistScaleBudgets,
  buildDevAssetManifest,
  buildDevNonBundledUrlHashes,
  buildPublicAssetHashes,
  buildServiceWorkerPrecacheUrls,
  collectDistNonBundledUrlHashes,
  emitMinifiedStaticData,
  isExcludedWebDataPath,
  stampDistHtmlFilesWithUrlHashes,
  stampDistWebmanifestIcons,
} from "./scripts/build-corpus-static.ts";
import {
  formatVersionedUrl,
  injectUrlHashesIntoHtml,
  REGISTERED_STATIC_URLS,
} from "./web/hashed-url-registry.ts";

function createServiceWorkerCompiler(rootDir: string): () => Promise<string> {
  const swSourcePath = path.resolve(rootDir, "web/sw/sw.ts");
  const publicDir = path.resolve(rootDir, "public");
  let cachedKey: string | null = null;
  let cachedCode: string | null = null;

  return async function compileServiceWorker(): Promise<string> {
    const swStat = fs.statSync(swSourcePath);
    const publicHashes = buildPublicAssetHashes(publicDir);
    const shellUrls = buildServiceWorkerPrecacheUrls(publicHashes);
    const cacheKey = `${String(swStat.mtimeMs)}:${JSON.stringify(shellUrls)}`;
    if (cachedKey === cacheKey && cachedCode !== null) {
      return cachedCode;
    }
    const tsSource = fs.readFileSync(swSourcePath, "utf8");
    const transformed = await transformWithEsbuild(tsSource, swSourcePath, {
      loader: "ts",
      target: "es2022",
      format: "iife",
      minify: true,
      define: {
        __SM_SHELL_URLS__: JSON.stringify(shellUrls),
      },
    });
    cachedKey = cacheKey;
    cachedCode = transformed.code;
    return transformed.code;
  };
}

function cssPublicAssetHashPlugin(): Plugin {
  const publicDir = path.resolve(import.meta.dirname, "public");
  return {
    name: "shem-mishmuel-css-public-asset-hash",
    enforce: "pre",
    transform(code, id) {
      const cleanId = id.split("?", 1)[0] ?? "";
      if (!cleanId.endsWith(".css") || !code.includes(REGISTERED_STATIC_URLS.sblHebrewFont)) {
        return null;
      }
      const publicHashes = buildPublicAssetHashes(publicDir);
      const fontHash = publicHashes[REGISTERED_STATIC_URLS.sblHebrewFont];
      if (fontHash === undefined) {
        return null;
      }
      const versionedFontUrl = formatVersionedUrl(
        REGISTERED_STATIC_URLS.sblHebrewFont,
        fontHash,
      );
      return {
        code: code.replace(
          /url\(\s*["']?\/fonts\/SBL_Hbrw\.ttf(?:\?v=[0-9a-f]{8})?["']?\s*\)/g,
          `url("${versionedFontUrl}")`,
        ),
        map: null,
      };
    },
  };
}

function serviceWorkerTsPlugin(compileServiceWorker: () => Promise<string>): Plugin {
  return {
    name: "shem-mishmuel-sw-ts",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const reqPath = req.url?.split("?", 1)[0];
        if (reqPath !== "/sw.js") {
          next();
          return;
        }
        void compileServiceWorker()
          .then((code) => {
            res.setHeader("Content-Type", "application/javascript; charset=utf-8");
            res.setHeader("Cache-Control", "no-store");
            res.end(code);
          })
          .catch((err: unknown) => {
            next(err);
          });
      });
    },
    async generateBundle() {
      const code = await compileServiceWorker();
      this.emitFile({
        type: "asset",
        fileName: "sw.js",
        source: code,
      });
    },
  };
}

function corpusStaticDataPlugin(compileServiceWorker: () => Promise<string>): Plugin {
  const rootDir = import.meta.dirname;
  const dataDir = path.resolve(rootDir, "data");
  const distDir = path.resolve(rootDir, "dist");
  const distDataDir = path.resolve(distDir, "data");

  return {
    name: "shem-mishmuel-corpus-static-data",
    transformIndexHtml: {
      order: "post",
      async handler(html, ctx) {
        // In `vite build`, `closeBundle()` stamps exact minified `dist/` hashes after all `dist/data/**` files are emitted.
        if (ctx.server === undefined) {
          return html;
        }
        const swCode = await compileServiceWorker();
        const devHashes = buildDevNonBundledUrlHashes({ rootDir, swCode });
        return injectUrlHashesIntoHtml(html, devHashes);
      },
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const rawUrl = req.url ?? "";
        let reqPath: string;
        try {
          reqPath = decodeURIComponent(rawUrl.split("?", 1)[0] ?? "");
        } catch {
          res.statusCode = 400;
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.end(JSON.stringify({ error: "Malformed URI" }));
          return;
        }
        if (!reqPath.startsWith("/data/") || !reqPath.endsWith(".json")) {
          next();
          return;
        }
        if (reqPath === "/data/asset_manifest.json") {
          const manifest = buildDevAssetManifest(dataDir);
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.setHeader("Cache-Control", "no-cache");
          res.end(JSON.stringify(manifest));
          return;
        }
        if (isExcludedWebDataPath(reqPath)) {
          res.statusCode = 404;
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.end(JSON.stringify({ error: "Excluded monolithic data path" }));
          return;
        }
        const relFromData = reqPath.slice("/data/".length);
        const candidateAbs = path.resolve(dataDir, relFromData);
        if (
          !candidateAbs.startsWith(`${dataDir}${path.sep}`) ||
          !fs.existsSync(candidateAbs) ||
          !fs.statSync(candidateAbs).isFile()
        ) {
          res.statusCode = 404;
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.end(JSON.stringify({ error: "Not found" }));
          return;
        }
        res.setHeader("Content-Type", "application/json; charset=utf-8");
        res.setHeader("Cache-Control", "no-cache");
        res.end(fs.readFileSync(candidateAbs));
      });
    },
    closeBundle() {
      emitMinifiedStaticData(dataDir, distDataDir);
      stampDistWebmanifestIcons(distDir);
      const distHashes = collectDistNonBundledUrlHashes(distDir);
      stampDistHtmlFilesWithUrlHashes(distDir, distHashes);
      assertDistScaleBudgets(distDir, distHashes);
    },
  };
}

const compileSw = createServiceWorkerCompiler(import.meta.dirname);

export default defineConfig({
  server: {
    watch: {
      ignored: [
        "**/local_db/**",
        "**/.venv/**",
        "**/.mypy_cache/**",
        "**/.ruff_cache/**",
        "**/.pytest_cache/**",
        "**/.hypothesis/**",
        "**/playwright-report/**",
        "**/test-results/**",
      ],
    },
  },
  optimizeDeps: {
    entries: [
      "index.html",
      "web/demos/index.html",
      "web/demos/designs/d1-quiet-codex.html",
      "web/demos/designs/d2-tzuras-hadaf.html",
      "web/demos/designs/d3-study-desk.html",
    ],
  },
  build: {
    rollupOptions: {
      input: {
        main: path.resolve(import.meta.dirname, "index.html"),
        demos: path.resolve(import.meta.dirname, "web/demos/index.html"),
        demoD1: path.resolve(import.meta.dirname, "web/demos/designs/d1-quiet-codex.html"),
        demoD2: path.resolve(import.meta.dirname, "web/demos/designs/d2-tzuras-hadaf.html"),
        demoD3: path.resolve(import.meta.dirname, "web/demos/designs/d3-study-desk.html"),
      },
    },
  },
  plugins: [
    cssPublicAssetHashPlugin(),
    react(),
    serviceWorkerTsPlugin(compileSw),
    corpusStaticDataPlugin(compileSw),
  ],
});
