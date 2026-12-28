import { $, el } from "./dom";
import { EXAMPLES } from "./examples";
import { moveFocus } from "./results";
import { startReveals, startStage, startStrip, startTabs } from "./story";
import { compare, openExample, share, startWorkspace } from "./workspace";

const root = document.documentElement;
const systemDark = matchMedia("(prefers-color-scheme: dark)");
const isDark = () => (root.dataset.theme ? root.dataset.theme === "dark" : systemDark.matches);
const nameTheme = () => {
  $("theme").textContent = isDark() ? "Light" : "Dark";
  document.querySelector("meta[name=theme-color]")!.setAttribute("content", isDark() ? "#171916" : "#e8e8e3");
};
function switchTheme() {
  root.dataset.theme = isDark() ? "light" : "dark";
  try {
    localStorage.setItem("theme", root.dataset.theme);
  } catch {
    // Without storage the choice lasts until the page is closed.
  }
  nameTheme();
}

const goTo = (id: string) => () => $(id).scrollIntoView();
const COMMANDS: [string, () => void][] = [
  ["Compare the two versions", () => (goTo("try")(), compare())],
  ["Copy a link to this comparison", share],
  ...EXAMPLES.map((e, i): [string, () => void] => [`Open example: ${e.name}`, () => (goTo("try")(), openExample(i))]),
  ["Switch between light and dark", switchTheme],
  ["Go to How it works", goTo("how")],
  ["Go to In your project", goTo("project")],
  ["Open the source on GitHub", () => location.assign("https://github.com/alshadnjr/paritylens")],
];

function startCommands() {
  const dialog = $<HTMLDialogElement>("commands");
  const search = $<HTMLInputElement>("command-search");
  const list = $("command-list");
  let shown: [string, () => void][] = [];
  let at = 0;
  const mark = (i: number) => {
    at = i;
    [...list.children].forEach((item, n) => item.setAttribute("aria-selected", String(n === i)));
    list.children[i]?.scrollIntoView({ block: "nearest" });
    if (shown.length) search.setAttribute("aria-activedescendant", `command-${i}`);
    else search.removeAttribute("aria-activedescendant");
  };
  const choose = (i: number) => {
    const act = shown[i]?.[1];
    if (!act) return;
    dialog.close();
    act();
  };
  const draw = () => {
    const words = search.value.toLowerCase().split(/\s+/);
    shown = COMMANDS.filter(([name]) => words.every((w) => name.toLowerCase().includes(w)));
    list.replaceChildren(...shown.map(([name], i) => {
      const item = el("li", { id: `command-${i}`, textContent: name, onclick: () => choose(i), onpointermove: () => at !== i && mark(i) });
      item.setAttribute("role", "option");
      return item;
    }));
    if (!shown.length) {
      const none = el("li", { className: "none", textContent: "No command with that name." });
      none.setAttribute("role", "option");
      none.setAttribute("aria-disabled", "true");
      list.append(none);
    }
    mark(0);
  };
  const open = () => {
    if (dialog.open) return;
    search.value = "";
    dialog.showModal();
    draw();
  };
  search.oninput = draw;
  search.onkeydown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (shown.length) mark((at + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(at);
    }
  };
  dialog.onclick = (e) => {
    if (e.target === dialog) dialog.close();
  };
  $("open-commands").onclick = open;
  addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (dialog.open) dialog.close();
      else open();
    } else if ((e.key === "j" || e.key === "k") && !e.metaKey && !e.ctrlKey && !e.altKey && !dialog.open) {
      if (!(e.target as HTMLElement).closest?.("input, textarea, [contenteditable=true]")) moveFocus(e.key === "j" ? 1 : -1);
    }
  });
  if (!/Mac|iPhone|iPad/.test(navigator.platform)) $("open-commands").querySelector("kbd")!.textContent = "Ctrl K";
}

$("theme").onclick = switchTheme;
systemDark.addEventListener("change", nameTheme);
nameTheme();
startStrip();
startStage();
startTabs();
startReveals();
startCommands();
void startWorkspace();
