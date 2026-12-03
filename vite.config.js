import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_DIR = path.resolve(__dirname, "web");
const DATA_DIR = path.resolve(__dirname, "data");
const DIST_DIR = path.resolve(__dirname, "dist");

function copyRecursive(src, dest) {
  if (!fs.existsSync(src)) return;
  const stat = fs.statSync(src);
  if (stat.isDirectory()) {
    fs.mkdirSync(dest, { recursive: true });
    for (const entry of fs.readdirSync(src)) {
      copyRecursive(path.join(src, entry), path.join(dest, entry));
    }
  } else {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.copyFileSync(src, dest);
  }
}

function shemStaticPlugin() {
  return {
    name: "shem-mishmuel-static-data",
    configureServer(server) {
      server.middlewares.use("/data", (req, res, next) => {
        const cleanUrl = (req.url || "/").split("?")[0];
        const safeRel = decodeURIComponent(cleanUrl).replace(/^\/+/, "");
        const filePath = path.resolve(DATA_DIR, safeRel);
        if (!filePath.startsWith(DATA_DIR) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
          return next();
        }
        if (filePath.endsWith(".json")) {
          res.setHeader("Content-Type", "application/json; charset=utf-8");
        }
        fs.createReadStream(filePath).pipe(res);
      });
    },
    closeBundle() {
      // Static web assets not directly processed by Vite's module graph
      for (const item of ["fonts", "icons", "favicon.ico", "favicon.svg", "site.webmanifest", "sw.js"]) {
        copyRecursive(path.join(WEB_DIR, item), path.join(DIST_DIR, item));
      }

      // Runtime corpus data only (exclude any non-runtime files)
      const distData = path.join(DIST_DIR, "data");
      fs.mkdirSync(distData, { recursive: true });
      for (const item of [
        "manifest.json",
        "toc.json",
        "themes.json",
        "unresolved_sources.json",
        "indexes",
        "audits",
        "maamarim",
      ]) {
        copyRecursive(path.join(DATA_DIR, item), path.join(distData, item));
      }

      // GitHub Pages SPA fallback + custom domain + .nojekyll
      const indexHtml = path.join(DIST_DIR, "index.html");
      if (fs.existsSync(indexHtml)) {
        fs.copyFileSync(indexHtml, path.join(DIST_DIR, "404.html"));
      }
      fs.writeFileSync(path.join(DIST_DIR, "CNAME"), "shem-mishmuel.slaks.net\n", "utf8");
      fs.writeFileSync(path.join(DIST_DIR, ".nojekyll"), "", "utf8");
    },
  };
}

export default defineConfig({
  root: WEB_DIR,
  publicDir: false,
  base: "/",
  appType: "spa",
  server: {
    port: 8765,
    strictPort: false,
  },
  build: {
    outDir: DIST_DIR,
    emptyOutDir: true,
    assetsDir: "assets",
  },
  plugins: [shemStaticPlugin()],
});
