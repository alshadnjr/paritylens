import { python } from "@codemirror/lang-python";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { EditorState } from "@codemirror/state";
import { keymap } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";
import { basicSetup, EditorView } from "codemirror";
import { $, copy, el } from "./dom";
import { EXAMPLES, type Intent, type Work } from "./examples";
import recorded from "./recorded.json";
import type { Answer, Ask, Report } from "./report";
import { render } from "./results";
import { fromLink, toLink } from "./share";

const colours = HighlightStyle.define([
  { tag: [t.keyword, t.operatorKeyword, t.controlKeyword, t.definitionKeyword], fontWeight: "500" },
  { tag: [t.comment, t.string], color: "var(--soft)" },
  { tag: [t.number, t.bool, t.null], color: "var(--accent)" },
]);
const look = EditorView.theme({
  "&": { backgroundColor: "transparent", color: "var(--ink)" },
  ".cm-content": { caretColor: "var(--ink)", padding: "0.75rem 0" },
  ".cm-cursor": { borderLeftColor: "var(--ink)" },
  ".cm-gutters": { backgroundColor: "transparent", color: "var(--soft)", border: "0" },
  ".cm-activeLine, .cm-activeLineGutter": { backgroundColor: "transparent" },
  "&.cm-focused .cm-activeLine": { backgroundColor: "var(--well)" },
  "& .cm-selectionBackground, &.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground": { backgroundColor: "var(--rule)" },
  "&.cm-focused .cm-matchingBracket": { backgroundColor: "var(--rule)" },
  ".cm-panels": { backgroundColor: "var(--well)", color: "var(--ink)" },
  ".cm-tooltip": { backgroundColor: "var(--sheet)", border: "1px solid var(--edge)" },
  ".cm-tooltip-autocomplete ul li[aria-selected]": { backgroundColor: "var(--ink)", color: "var(--page)" },
});

let before: EditorView;
let after: EditorView;
let worker: Worker | undefined;
let run = 0;
let quietEdit = false;

const intent = () => document.querySelector<HTMLInputElement>("#intent input:checked")!.value as Intent;
const current = (): Work => ({ before: before.state.doc.toString(), after: after.state.doc.toString(), intent: intent(), rule: $<HTMLInputElement>("rule").value });
const status = (text: string) => ($("status").textContent = text);

function editor(id: string, onRun: () => void): EditorView {
  return new EditorView({
    parent: $(id),
    state: EditorState.create({
      extensions: [
        keymap.of([{ key: "Mod-Enter", run: () => (onRun(), true) }]),
        basicSetup,
        python(),
        syntaxHighlighting(colours),
        look,
        EditorView.contentAttributes.of({ "aria-labelledby": `${id}-label`, autocapitalize: "off", tabindex: "0" }),
        EditorView.updateListener.of((u) => {
          if (u.docChanged && !quietEdit) edited();
        }),
      ],
    }),
  });
}

/** The results on screen belong to older code from here on. */
function edited() {
  for (const chip of $("examples").children) chip.setAttribute("aria-pressed", "false");
  if ($("results").childElementCount && !busy()) status("The code has changed since this result. Compare again to update it.");
}

function setIntent(value: Intent) {
  document.querySelector<HTMLInputElement>(`#intent input[value="${value}"]`)!.checked = true;
  $("rule-box").hidden = value !== "rule";
}

function load(work: Work) {
  stop();
  quietEdit = true;
  before.dispatch({ changes: { from: 0, to: before.state.doc.length, insert: work.before } });
  after.dispatch({ changes: { from: 0, to: after.state.doc.length, insert: work.after } });
  quietEdit = false;
  setIntent(work.intent);
  $<HTMLInputElement>("rule").value = work.rule;
  $("notice").hidden = true;
  $("results").replaceChildren();
  status("");
}

export function openExample(i: number) {
  load(EXAMPLES[i]);
  [...$("examples").children].forEach((chip, n) => chip.setAttribute("aria-pressed", String(n === i)));
  if (i === 0) render(recorded.report as Report, false, false);
  else status("Press Compare to run it.");
}

const busy = () => !$("progress").hidden;
function setBusy(on: boolean) {
  $("progress").hidden = $("stop").hidden = !on;
  $<HTMLButtonElement>("run").disabled = on;
}
const progress = (part: number) => (($("progress").firstElementChild as HTMLElement).style.transform = `scaleX(${part})`);

function stop() {
  if (!busy()) return;
  worker?.terminate();
  worker = undefined;
  run += 1;
  setBusy(false);
}

export function compare() {
  if (busy()) return;
  const work = current();
  if (work.intent === "rule" && !work.rule.trim()) {
    status("Write when the change is expected, such as total > 1000.");
    $("rule").focus();
    return;
  }
  const id = ++run;
  progress(0.05);
  setBusy(true);
  status("Starting");
  if (!worker) {
    worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
    worker.onerror = () => failed("Python could not start here. Check your connection and try again.");
  }
  worker.onmessage = ({ data }: MessageEvent<Answer>) => {
    if (data.id !== run) return;
    if (data.type === "progress") {
      progress(data.part);
      status(data.text);
    } else if (data.type === "failed") {
      failed(`Python stopped: ${data.text}`);
    } else {
      setBusy(false);
      status("");
      render(data.report, work.intent !== "show", true);
      $("headline").focus({ preventScroll: true });
      $("results").scrollIntoView({ block: "nearest" });
    }
  };
  const expect = work.intent === "rule" ? work.rule : null;
  worker.postMessage({ id, before: work.before, after: work.after, expect } satisfies Ask);
}

function failed(text: string) {
  worker?.terminate();
  worker = undefined;
  run += 1;
  setBusy(false);
  status(text);
}

export async function share() {
  const link = await toLink(current());
  if (link.length > 30_000) return void status("This code is too long for a link. Share the files instead.");
  await copy(link, "Link copied. It holds both versions of your code, so share it with care.");
}

async function openLink() {
  try {
    const work = await fromLink(location.hash);
    if (!work) return false;
    load(work);
    for (const chip of $("examples").children) chip.setAttribute("aria-pressed", "false");
    $("notice").textContent = "This code came from a link. Read it first, then press Compare to run it in your browser.";
  } catch {
    $("notice").textContent = "That link is damaged or was cut short, so here is an example instead.";
    openExample(0);
    $("notice").textContent = "That link is damaged or was cut short, so here is an example instead.";
  }
  $("notice").hidden = false;
  $("try").scrollIntoView();
  return true;
}

export async function startWorkspace() {
  before = editor("before", compare);
  after = editor("after", compare);
  $("examples").append(...EXAMPLES.map((e, i) => el("button", { type: "button", className: "chip", textContent: e.name, onclick: () => openExample(i) })));
  $("run").onclick = compare;
  $("stop").onclick = () => {
    stop();
    status("Stopped.");
  };
  $("share").onclick = share;
  $("intent").addEventListener("change", () => {
    setIntent(intent());
    if (intent() === "rule") $("rule").focus();
    edited();
  });
  $("rule").addEventListener("input", edited);
  $("rule").addEventListener("keydown", (e) => {
    if (e.key === "Enter") compare();
  });
  addEventListener("hashchange", openLink);
  if (!(await openLink())) openExample(0);
}
