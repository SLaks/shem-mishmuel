import fs from "node:fs";
import path from "node:path";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig, transformWithEsbuild } from "vite";

function serviceWorkerTsPlugin(): Plugin {
  const swSourcePath = path.resolve(import.meta.dirname, "web/sw/sw.ts");

  async function compileServiceWorker(): Promise<string> {
    const tsSource = fs.readFileSync(swSourcePath, "utf8");
    const transformed = await transformWithEsbuild(tsSource, swSourcePath, {
      loader: "ts",
      target: "es2022",
      format: "iife",
      minify: true,
    });
    return transformed.code;
  }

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
    react(),
    serviceWorkerTsPlugin(),
    {
      name: "copy-404",
      apply: "build",
      closeBundle() {
        fs.copyFileSync("dist/index.html", "dist/404.html");
      },
    },
  ],
});
