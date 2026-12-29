// What the Python engine answers. See `_report` in src/paritylens/engine.py.
export interface Example { call: string; old: string; new: string; text: string; test: string | null }
export interface Finding { kind: string; expected: boolean; count: number; examples: Example[] }
export interface Checked {
  name: string;
  why: "edited" | "affected";
  verdict: "changed" | "same" | "skipped" | "unsteady" | "signature";
  signature: string | null;
  note: string | null;
  findings: Finding[];
  compared: number;
  lines?: number;
  reached?: number;
  missed?: number[];
}
export interface Report { headline: string; error: string | null; surprises: number; functions: Checked[]; added: string[]; removed: string[]; outside: boolean }

export type Ask = { id: number; before: string; after: string; expect: string | null };
export type Answer =
  | { id: number; type: "progress"; text: string; part: number }
  | { id: number; type: "done"; report: Report }
  | { id: number; type: "failed"; text: string };
