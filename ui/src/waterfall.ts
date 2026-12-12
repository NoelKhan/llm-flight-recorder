import type { Span } from "./api";

export type Bar = { span: Span; depth: number; left: number; width: number };

/** Order spans depth-first by start time and place each as a bar (percent of the trace). */
export function layout(spans: Span[]): Bar[] {
  if (spans.length === 0) return [];
  const ids = new Set(spans.map((s) => s.span_id));
  const children = new Map<string, Span[]>();
  const roots: Span[] = [];
  for (const s of spans) {
    if (s.parent_id && ids.has(s.parent_id)) {
      const list = children.get(s.parent_id) ?? [];
      list.push(s);
      children.set(s.parent_id, list);
    } else {
      roots.push(s);
    }
  }
  const t0 = Math.min(...spans.map((s) => s.start_ns));
  const t1 = Math.max(...spans.map((s) => s.end_ns));
  const total = Math.max(t1 - t0, 1);
  const byStart = (a: Span, b: Span) => a.start_ns - b.start_ns;
  const out: Bar[] = [];
  const walk = (s: Span, depth: number) => {
    const left = ((s.start_ns - t0) / total) * 100;
    const width = Math.max(((s.end_ns - s.start_ns) / total) * 100, 0.4);
    out.push({ span: s, depth, left, width: Math.min(width, 100 - left) });
    for (const c of (children.get(s.span_id) ?? []).sort(byStart)) walk(c, depth + 1);
  };
  for (const r of roots.sort(byStart)) walk(r, 0);
  return out;
}

export function fmtMs(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${ms.toFixed(1)} ms`;
}

export function fmtTime(ns: number): string {
  return new Date(ns / 1e6).toLocaleString();
}
