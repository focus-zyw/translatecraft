// From repository root: npm install --prefix .venv/harper-build --ignore-scripts harper.js@3.2.0 esbuild
const { copyFileSync } = require("node:fs");
const { resolve } = require("node:path");
const deps = resolve(".venv/harper-build/node_modules");
const pkg = deps + "/harper.js";
const out = "translatecraft/static/";
require(deps + "/esbuild").buildSync({
  stdin: {
    contents: 'export {Dialect, LocalLinter, SuggestionKind} from "harper.js"; export {binary} from "harper.js/binary";',
    resolveDir: resolve(".venv/harper-build"),
  },
  bundle: true, minify: true, format: "esm", target: "es2022", external: ["fs"],
  banner: {js: "/*! Harper.js " + require(pkg + "/package.json").version + " | Apache-2.0 | see harper-LICENSE.txt */"},
  outfile: out + "harper.js",
});
copyFileSync(pkg + "/dist/harper_wasm_bg.wasm", out + "harper_wasm_bg.wasm");
copyFileSync(pkg + "/LICENSE", out + "harper-LICENSE.txt");
