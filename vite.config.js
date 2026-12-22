import fs from "node:fs";
import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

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
    entries: ["index.html", "web/demos/index.html"],
  },
  build: {
    rollupOptions: {
      input: {
        main: path.resolve(import.meta.dirname, "index.html"),
        demos: path.resolve(import.meta.dirname, "web/demos/index.html"),
      },
    },
  },
  plugins: [
    react(),
    {
      name: "copy-404",
      apply: "build",
      closeBundle() {
        fs.copyFileSync("dist/index.html", "dist/404.html");
      },
    },
  ],
});
