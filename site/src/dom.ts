export const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

/** Makes an element. Text is always set as text, so code and results can never become markup. */
export function el<K extends keyof HTMLElementTagNameMap>(tag: K, props: Partial<HTMLElementTagNameMap[K]> & { n?: number } = {}, ...children: (Node | string | null | false)[]) {
  const { n, ...rest } = props;
  const node = Object.assign(document.createElement(tag), rest);
  if (n !== undefined) node.style.setProperty("--n", String(n));
  node.append(...children.filter((c): c is Node | string => c !== null && c !== false));
  return node;
}

/** True if it worked. Some browsers and settings refuse. */
export async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/** The button itself says what happened, so nothing has to cover the page. */
export function withCopy(pre: HTMLPreElement): HTMLElement {
  const button = el("button", { type: "button", className: "copy", textContent: "Copy" });
  button.setAttribute("aria-label", "Copy this code");
  let timer = 0;
  button.onclick = async () => {
    const done = await copy(pre.textContent ?? "");
    if (!done) getSelection()?.selectAllChildren(pre);
    button.textContent = done ? "Copied" : "Selected";
    $("heard").textContent = done ? "Copied." : "Your browser did not allow copying. The code is selected, so you can copy it yourself.";
    clearTimeout(timer);
    timer = window.setTimeout(() => (button.textContent = "Copy"), 2500);
  };
  const box = el("div", { className: "with-copy" });
  pre.replaceWith(box);
  pre.tabIndex = 0;
  box.append(pre, button);
  return box;
}

export const calm = matchMedia("(prefers-reduced-motion: reduce)");
