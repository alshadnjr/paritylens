import { $, el, withCopy } from "./dom";
import type { Checked, Finding, Report } from "./report";

type State = "surprise" | "expected" | "same" | "unchecked";
const NAMES: Record<State, string> = { surprise: "Surprise", expected: "Expected", same: "No difference", unchecked: "Not checked" };
let judged = false;

function stateOf(f: Checked): State {
  if (f.verdict === "signature" || f.findings.some((x) => !x.expected)) return "surprise";
  if (f.verdict === "changed") return "expected";
  return f.verdict === "same" ? "same" : "unchecked";
}

// Until the person says what the change was for, a difference is only a difference.
const nameOf = (state: State) => (state === "surprise" && !judged ? "Different" : NAMES[state]);

function brief(f: Checked): string {
  if (f.findings.length) return f.findings[0].examples[0].text;
  if (f.signature) return `Its parameters changed: ${f.signature}.`;
  return f.note ?? `The same on all ${f.compared} inputs.`;
}

function reach(f: Checked): string | null {
  if (!f.compared || f.lines === undefined) return null;
  const missed = f.missed ?? [];
  const lines = f.reached === f.lines ? `all ${f.lines} lines` : `${f.reached} of ${f.lines} lines`;
  const rest = missed.length ? ` Not reached: line ${missed.slice(0, 8).join(", ")}${missed.length > 8 ? " and more" : ""}.` : "";
  return `Compared on ${f.compared} input${f.compared === 1 ? "" : "s"}, which ran ${f.lines === 1 ? "its only line" : lines} of the new version.${rest}`;
}

function finding(f: Checked, x: Finding): HTMLElement {
  const first = x.examples[0];
  const rows = x.examples.map((e) =>
    el("dl", {},
      el("div", {}, el("dt", { textContent: "Input" }), el("dd", { textContent: e.call })),
      el("div", {}, el("dt", { textContent: "Before" }), el("dd", { textContent: e.old })),
      el("div", { className: "now" }, el("dt", { textContent: "Now" }), el("dd", { textContent: e.new })),
    ),
  );
  const title = judged ? (x.expected ? "Expected" : "Surprise") : "Difference";
  return el("div", { className: "found-item" },
    el("h4", {}, title, el("small", { textContent: `on ${x.count} of ${f.compared} inputs` })),
    el("p", { className: "sentence", textContent: first.text }),
    el("div", { className: "cards" }, ...rows),
  );
}

function row(f: Checked, n: number): HTMLDetailsElement {
  const state = stateOf(f);
  const tests = f.findings.filter((x) => !x.expected).flatMap((x) => x.examples.map((e) => e.test)).filter(Boolean);
  const inside = el("div", { className: "inside" }, ...f.findings.map((x) => finding(f, x)));
  if (f.signature) inside.append(el("p", { className: "sentence", textContent: `Its parameters changed: ${f.signature}.` }));
  if (f.note) inside.append(el("p", { textContent: f.note }));
  if (tests.length) {
    const pre = el("pre", {}, el("code", { textContent: `${tests.some((t) => t!.includes("pytest.")) ? "import pytest\n\n\n" : ""}${tests.join("\n\n")}` }));
    const box = el("div", { className: "keep" }, pre);
    withCopy(pre);
    inside.append(el("div", { className: "found-item" }, el("h4", { textContent: "A test that keeps the old behaviour" }), box));
  }
  const text = reach(f);
  if (text) inside.append(el("p", { className: "meta", textContent: text }));
  const item = el("details", { className: "fn", n, open: n === 0 && state !== "same" },
    el("summary", {},
      el("code", { textContent: f.name }),
      el("span", { className: `state ${state}`, textContent: nameOf(state) }),
      el("span", { className: "brief", textContent: brief(f) }),
      el("i"),
    ),
    inside,
  );
  item.dataset.state = state;
  return item;
}

export function render(report: Report, withIntent: boolean, fresh: boolean) {
  judged = withIntent;
  const box = $("results");
  const rows = report.functions.map(row);
  const head = el("div", { className: "results-head" }, el("h3", { id: "headline", textContent: report.headline, tabIndex: -1 }));
  const states = (Object.keys(NAMES) as State[]).filter((s) => rows.some((r) => r.dataset.state === s));
  if (states.length > 1) {
    const chips = el("div", { className: "chips" });
    chips.setAttribute("role", "group");
    chips.setAttribute("aria-label", "Show only");
    const pick = (state: State | null, button: HTMLButtonElement) => {
      for (const r of rows) r.hidden = state !== null && r.dataset.state !== state;
      for (const c of chips.children) c.setAttribute("aria-pressed", String(c === button));
    };
    for (const state of [null, ...states]) {
      const count = state ? rows.filter((r) => r.dataset.state === state).length : rows.length;
      const button = el("button", { type: "button", className: "chip" }, state ? nameOf(state) : "All", " ", el("b", { textContent: String(count) }));
      button.setAttribute("aria-pressed", String(state === null));
      button.onclick = () => pick(state, button);
      chips.append(button);
    }
    head.append(chips);
  }
  const extra = (["added", "removed"] as const)
    .filter((k) => report[k].length)
    .map((k) => el("p", { className: "status", textContent: `${k === "added" ? "New" : "Removed"}, so there is nothing to compare: ${report[k].join(", ")}` }));
  if (report.outside && rows.length) extra.push(el("p", { className: "status", textContent: "Code outside functions also changed. It was not compared." }));
  box.classList.remove("fresh");
  void box.offsetWidth;
  box.classList.toggle("fresh", fresh);
  box.replaceChildren(head, ...rows, ...extra);
}

/** j and k move through the results, as in a mail or issue list. */
export function moveFocus(step: 1 | -1) {
  const all = [...$("results").querySelectorAll<HTMLElement>(".fn:not([hidden]) > summary")];
  if (!all.length) return;
  const now = all.indexOf(document.activeElement as HTMLElement);
  all[now < 0 ? 0 : Math.max(0, Math.min(all.length - 1, now + step))].focus();
}
