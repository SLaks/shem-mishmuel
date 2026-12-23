import fs from "node:fs";
import { registerHooks } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

/**
 * Synchronous Node.js module resolution hook so untouched test files importing
 * relative `../../web/*.js` paths resolve to the migrated `../../web/*.ts` modules.
 */
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (
      specifier.endsWith(".js") &&
      (specifier.startsWith("./") || specifier.startsWith("../")) &&
      typeof context.parentURL === "string" &&
      context.parentURL.startsWith("file:")
    ) {
      const candidateUrl = new URL(specifier, context.parentURL);
      const jsPath = fileURLToPath(candidateUrl);
      if (!fs.existsSync(jsPath)) {
        const tsPath = `${jsPath.slice(0, -3)}.ts`;
        if (fs.existsSync(tsPath)) {
          return nextResolve(pathToFileURL(tsPath).href, context);
        }
      }
    }
    return nextResolve(specifier, context);
  },
});
