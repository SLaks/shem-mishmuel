import fs from "node:fs";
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
    entries: ["index.html"],
  },
  plugins: [
    {
      name: "copy-404",
      apply: "build",
      closeBundle() {
        fs.copyFileSync("dist/index.html", "dist/404.html");
      },
    },
  ],
});
