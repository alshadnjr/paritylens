// Runs Python away from the page, so a slow function can never freeze it and can always be stopped.
import { loadPyodide, type PyodideInterface } from "pyodide";
import engine from "../../src/paritylens/engine.py?raw";
import inputs from "../../src/paritylens/inputs.py?raw";
import runner from "../../src/paritylens/runner.py?raw";
import type { Answer, Ask } from "./report";

const say = (answer: Answer) => postMessage(answer);
let python: Promise<PyodideInterface> | undefined;

async function start(): Promise<PyodideInterface> {
  const py = await loadPyodide({ indexURL: new URL(`${import.meta.env.BASE_URL}pyodide/`, location.origin).href });
  py.FS.mkdirTree("/lib/paritylens");
  const files = { "__init__.py": "", "engine.py": engine, "inputs.py": inputs, "runner.py": runner };
  for (const [name, text] of Object.entries(files)) py.FS.writeFile(`/lib/paritylens/${name}`, text);
  py.runPython(`
import sys
sys.path.insert(0, "/lib")
sys.dont_write_bytecode = True
import json
from paritylens.engine import compare

def answer(before, after, expect, progress):
    return json.dumps(compare(before, after, expect=expect or None, progress=progress))
`);
  // Python has everything it needs now. Code that is pasted in has no business with the network.
  for (const name of ["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "WebTransport", "importScripts", "indexedDB", "caches", "BroadcastChannel"]) {
    Object.defineProperty(self, name, { value: undefined, configurable: false, writable: false });
  }
  return py;
}

onmessage = async ({ data }: MessageEvent<Ask>) => {
  const { id, before, after, expect } = data;
  try {
    if (!python) say({ id, type: "progress", text: "Getting Python ready. This is a one-time download.", part: 0.15 });
    python ??= start();
    const py = await python;
    say({ id, type: "progress", text: "Reading the change", part: 0.5 });
    let seen = 0;
    const answer = py.globals.get("answer");
    const text: string = answer(before, after, expect, (name: string) => {
      seen += 1;
      say({ id, type: "progress", text: `Running both versions of ${name}`, part: 1 - 0.45 / (seen + 0.5) });
    });
    answer.destroy();
    say({ id, type: "done", report: JSON.parse(text) });
  } catch (error) {
    python = undefined;
    say({ id, type: "failed", text: error instanceof Error ? error.message.trim().split("\n").at(-1)! : String(error) });
  }
};
