/* life's screens: every domain's ui/*.page.tsx, through src/life/boot.tsx, built into one script
   (src/life/core/web/static/life-react.js) that base.html loads after app.js. The build is committed:
   the server needs no Node. Its first line names the hash of the sources it was built from, and
   tests/web/test_react_build.py fails when the sources changed and it was not built again. */
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { defineConfig } from "vite";

const ROOT = import.meta.dirname;
const SOURCES = join(ROOT, "src", "life");

function walk(dir: string, out: string[]): string[] {
  for (const name of readdirSync(dir)) {
    if (name === "__pycache__" || name === "node_modules") continue;
    const path = join(dir, name);
    if (statSync(path).isDirectory()) walk(path, out);
    else if (/\.(ts|tsx)$/.test(name)) out.push(path);
  }
  return out;
}

/* sha256 over each source (by its path under the repo, sorted) and package.json; line ends do not count */
export function sourcesHash(): string {
  const files = walk(SOURCES, []).map((p) => relative(ROOT, p).split(sep).join("/")).sort();
  files.push("package.json");
  const hash = createHash("sha256");
  for (const file of files) {
    hash.update(file + "\n");
    hash.update(readFileSync(join(ROOT, file), "utf8").replace(/\r/g, ""));
    hash.update("\n");
  }
  return hash.digest("hex");
}

export default defineConfig({
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  build: {
    outDir: "src/life/core/web/static",
    emptyOutDir: false,
    copyPublicDir: false,
    modulePreload: false,
    minify: true,
    target: "es2020",
    lib: {
      entry: "src/life/boot.tsx",
      formats: ["iife"],
      name: "LifeReact",
      fileName: () => "life-react.js",
    },
  },
  plugins: [
    {
      name: "life-sources-banner",
      /* after minifying, so the line stays */
      generateBundle(_options, bundle) {
        for (const chunk of Object.values(bundle)) {
          if (chunk.type === "chunk") chunk.code = `/* life-react sources ${sourcesHash()} */
` + chunk.code;
        }
      },
    },
  ],
});
