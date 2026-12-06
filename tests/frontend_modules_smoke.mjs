/* Imports every frontend ES module except the browser entry point (main.js).
   A bare undefined identifier, bad top-level reference, or import-cycle error
   fails here instead of leaving the deployed SPA stuck on its loading screen. */
import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const root = new URL("../frontend/js/", import.meta.url).pathname;

function walk(directory) {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    return statSync(path).isDirectory()
      ? walk(path)
      : path.endsWith(".js")
        ? [path]
        : [];
  });
}

const files = walk(root).filter((path) => !path.endsWith("/main.js"));
let failed = false;

for (const file of files) {
  try {
    await import(pathToFileURL(file).href);
  } catch (error) {
    failed = true;
    console.error(`FAIL ${file}\n${error && error.stack ? error.stack : error}`);
  }
}

if (failed) {
  process.exit(1);
}
console.log(`Imported ${files.length} frontend modules successfully.`);
