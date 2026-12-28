import { copyFileSync, mkdirSync } from "node:fs";
import { defineConfig } from "vite";

// Python is served from this site itself, so pasted code never depends on, or talks to, another server.
const PYTHON = ["pyodide.asm.mjs", "pyodide.asm.wasm", "pyodide-lock.json", "python_stdlib.zip"];

export default defineConfig({
  base: "/paritylens/",
  build: { target: "es2023" },
  worker: { format: "es" },
  server: { fs: { allow: [".."] } },
  optimizeDeps: { exclude: ["pyodide"] },
  plugins: [
    {
      name: "bring-python",
      buildStart() {
        mkdirSync("public/pyodide", { recursive: true });
        for (const file of PYTHON) copyFileSync(`node_modules/pyodide/${file}`, `public/pyodide/${file}`);
      },
    },
  ],
});
