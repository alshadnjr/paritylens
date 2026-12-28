// The whole comparison travels in the part of the link after "#", which browsers never send to a server.
import type { Work } from "./examples";

const LIMIT = 200_000;

async function pipe(bytes: Uint8Array<ArrayBuffer>, through: TransformStream, limit = Infinity): Promise<Uint8Array> {
  const reader = new Blob([bytes]).stream().pipeThrough(through).getReader();
  const parts: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > limit) throw new Error("too large");
    parts.push(value);
  }
  const all = new Uint8Array(size);
  let at = 0;
  for (const part of parts) {
    all.set(part, at);
    at += part.length;
  }
  return all;
}

export async function toLink(work: Work): Promise<string> {
  const packed = await pipe(new TextEncoder().encode(JSON.stringify(work)), new CompressionStream("deflate-raw"));
  let text = "";
  for (const byte of packed) text += String.fromCharCode(byte);
  const code = btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `${location.origin}${location.pathname}#c=${code}`;
}

export async function fromLink(hash: string): Promise<Work | null> {
  if (!hash.startsWith("#c=")) return null;
  const text = atob(hash.slice(3).replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = Uint8Array.from(text, (c) => c.charCodeAt(0));
  const work = JSON.parse(new TextDecoder().decode(await pipe(bytes, new DecompressionStream("deflate-raw"), LIMIT)));
  if (typeof work?.before !== "string" || typeof work?.after !== "string") throw new Error("not a comparison");
  const intent = ["show", "none", "rule"].includes(work.intent) ? work.intent : "show";
  return { before: work.before, after: work.after, intent, rule: typeof work.rule === "string" ? work.rule.slice(0, 500) : "" };
}
