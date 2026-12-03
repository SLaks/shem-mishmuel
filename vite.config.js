import fs from "node:fs";
import { defineConfig } from "vite";

export default defineConfig({
  server: {
    watch: { ignored: ["**/local_db/**"] },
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
