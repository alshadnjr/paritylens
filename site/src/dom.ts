export const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

/** Makes an element. Text is always set as text, so code and results can never become markup. */
export function el<K extends keyof HTMLElementTagNameMap>(tag: K, props: Partial<HTMLElementTagNameMap[K]> & { n?: number } = {}, ...children: (Node | string | null | false)[]) {
  const { n, ...rest } = props;
  const node = Object.assign(document.createElement(tag), rest);
  if (n !== undefined) node.style.setProperty("--n", String(n));
  node.append(...children.filter((c): c is Node | string => c !== null && c !== false));
  return node;
}

let timer = 0;
export function toast(text: string) {
  const box = $("toast");
  box.textContent = text;
  box.classList.add("on");
  clearTimeout(timer);
  timer = window.setTimeout(() => box.classList.remove("on"), 4000);
}

export async function copy(text: string, done: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast(done);
  } catch {
    toast("Your browser did not allow copying. Select the text and copy it yourself.");
  }
}

export function withCopy(pre: HTMLPreElement): HTMLElement {
  const button = el("button", { type: "button", className: "copy", textContent: "Copy" });
  button.setAttribute("aria-label", "Copy this code");
  button.onclick = () => copy(pre.textContent ?? "", "Copied");
  const box = el("div", { className: "with-copy" });
  pre.replaceWith(box);
  pre.tabIndex = 0;
  box.append(pre, button);
  return box;
}

export const calm = matchMedia("(prefers-reduced-motion: reduce)");
