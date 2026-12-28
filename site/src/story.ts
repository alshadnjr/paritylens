import { $, calm, el, withCopy } from "./dom";
import recorded from "./recorded.json";

/** The strip at the top: the same two rules as the first example, on every total from 480 to 520. */
export function startStrip() {
  const from = 480;
  const old = (total: number) => (total >= 500 ? 0 : 40);
  const now = (total: number) => (total > 500 ? 0 : 40);
  const ticks = $("ticks");
  for (let i = 0; i <= 40; i++) {
    const total = from + i;
    const names = ["tick", old(total) ? "" : "free-old", now(total) ? "" : "free-new", old(total) !== now(total) ? "differs" : ""];
    ticks.append(el("span", { className: names.filter(Boolean).join(" "), n: i }));
  }
  const scrub = $<HTMLInputElement>("scrub");
  const lens = $("lens");
  let shown = -1;
  let at = 4;
  let aim = 4;
  let frame = 0;
  let touched = false;

  const read = (total: number) => {
    if (total === shown) return;
    shown = total;
    const found = old(total) !== now(total);
    const part = (name: string, value: number) => el("span", {}, el("small", { textContent: name }), String(value));
    $("reading").replaceChildren(
      part("Total", total), part("Before", old(total)), part("Now", now(total)),
      el("p", { textContent: found ? "Here it is. An order of exactly 500 now pays 40 for shipping." : "Both versions agree." }),
    );
    $("reading").classList.toggle("found", found);
    lens.classList.toggle("found", found);
  };
  const place = () => {
    // The lens is three ticks wide, so one tick is a third of its own width.
    lens.style.transform = `translateX(${((at - 1) / 3) * 100}%)`;
    read(from + Math.round(at));
  };
  const step = () => {
    at += (aim - at) * 0.16;
    if (Math.abs(aim - at) < 0.01) at = aim;
    place();
    frame = at === aim ? 0 : requestAnimationFrame(step);
  };
  const go = (to: number) => {
    aim = to;
    if (calm.matches) {
      at = to;
      place();
    } else if (!frame) frame = requestAnimationFrame(step);
  };
  scrub.addEventListener("input", () => {
    touched = true;
    go(Number(scrub.value) - from);
  });
  $("strip").querySelector(".readings")!.addEventListener("pointermove", (e) => {
    const p = e as PointerEvent;
    if (p.pointerType !== "mouse" || p.buttons) return;
    touched = true;
    const box = ticks.getBoundingClientRect();
    const i = Math.max(0, Math.min(40, Math.floor(((p.clientX - box.left) / box.width) * 41)));
    scrub.value = String(from + i);
    go(i);
  });
  place();
  // It finds the difference by itself once, then waits for you.
  setTimeout(() => {
    if (touched) return;
    scrub.value = "500";
    go(20);
  }, calm.matches ? 0 : 1100);
}

/** Three scenes that change as the steps scroll past. */
export function startStage() {
  const lines: [string, string, string?][] = [
    ["hit", "FREE_FROM = 499", "edited"],
    ["", ""],
    ["reach", "def shipping(total):", "uses it"],
    ["reach", "    return 0 if total >= FREE_FROM else 40"],
    ["", ""],
    ["reach", "def checkout(total):", "calls shipping"],
    ["reach", "    return total + shipping(total)"],
    ["", ""],
    ["off", "def greet(name):", "not touched"],
    ["off", "    return f\"Hello {name}\""],
  ];
  $("scene-read").append(...lines.map(([kind, code, note]) => el("p", { className: kind }, code || " ", note ? el("em", { textContent: note }) : null)));
  $("scene-run").append(el("div", { className: "grid" }, // Whole rows move, not 240 squares, so a slow phone keeps up.
    ...recorded.story.tried.match(/.{1,20}/g)!.map((row, n) => el("div", { n }, ...[...row].map((d) => el("i", { className: d === "1" ? "d" : "" }))))));
  const { ladder, old, new: now } = recorded.story;
  $("scene-shrink").append(...ladder.map((code, n) =>
    el("p", { n, className: n === ladder.length - 1 ? "last" : "" }, code, n === ladder.length - 1 ? el("small", { textContent: `Before, it ${old}. Now it ${now.replace("returned", "returns")}.` }) : null)));
  const steps = [...$("steps").children];
  const watch = new IntersectionObserver((entries) => {
    for (const e of entries) if (e.isIntersecting) $("stage").dataset.step = String(steps.indexOf(e.target));
  }, { rootMargin: matchMedia("(max-width: 60rem)").matches ? "-80% 0px -19% 0px" : "-55% 0px -44% 0px" });
  steps.forEach((s) => watch.observe(s));
}

export function startTabs() {
  const list = $("tablist");
  const tabs = [...list.querySelectorAll<HTMLButtonElement>("[role=tab]")];
  const pick = (i: number, focus = false) => {
    tabs.forEach((tab, n) => {
      tab.setAttribute("aria-selected", String(n === i));
      tab.tabIndex = n === i ? 0 : -1;
      $(`panel-${n}`).hidden = n !== i;
    });
    list.style.setProperty("--at", String(i));
    if (focus) tabs[i].focus();
  };
  tabs.forEach((tab, i) => {
    tab.onclick = () => pick(i);
    tab.onkeydown = (e) => {
      const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
      if (to === undefined) return;
      e.preventDefault();
      pick((to + tabs.length) % tabs.length, true);
    };
  });
  document.querySelectorAll<HTMLPreElement>("[role=tabpanel] pre").forEach(withCopy);
}

export function startReveals() {
  const parts = document.querySelectorAll(".section-head, .table-wrap, .tabs, .limits > *, .how > h2, footer .big");
  const watch = new IntersectionObserver((entries) => {
    for (const e of entries) if (e.isIntersecting) {
      e.target.classList.add("in");
      watch.unobserve(e.target);
    }
  }, { rootMargin: "0px 0px -8% 0px" });
  parts.forEach((p) => {
    p.classList.add("reveal");
    watch.observe(p);
  });
  const links = [...document.querySelectorAll<HTMLAnchorElement>("nav a[href^='#']")];
  const here = new IntersectionObserver((entries) => {
    for (const e of entries) {
      const link = links.find((a) => a.hash === `#${e.target.id}`);
      if (e.isIntersecting) link?.setAttribute("aria-current", "true");
      else link?.removeAttribute("aria-current");
    }
  }, { rootMargin: "-50% 0px -49% 0px" });
  links.forEach((a) => here.observe($(a.hash.slice(1))));
}
