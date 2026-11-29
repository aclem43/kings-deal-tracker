import { DAY, historyReady, isProduct, shortName, today, type Item, type Product } from "./data";

// Price history as step series: each point holds until the next one. A null value is a
// gap (not on sale that way that day), so the line breaks rather than inventing a price.
//
// The whole history (`hf`, `o`) comes from history.json, loaded on demand (loadHistory).
// Until then only the recent `h` from data.json is known. The series below read
// `historyReady`, so anything computed from them re-runs when the rest arrives.

export interface Point { d: string; v: number | null }
export interface Series {
  key: string;
  label: string;
  points: Point[];
  slot: number; // categorical colour slot, 1-based; follows the entity, never its rank
  main?: boolean;
}

export const TODAY = today.toISOString().slice(0, 10);
export const dayNum = (iso: string) => Math.round(new Date(iso + "T00:00:00Z").getTime() / DAY);
export const isoOf = (n: number) => new Date(n * DAY).toISOString().slice(0, 10);

// The value in effect on `day`; undefined before the series starts.
export function valueAt(points: Point[], day: string): number | null | undefined {
  let hit: Point | undefined;
  for (const p of points) {
    if (p.d > day) break;
    hit = p;
  }
  return hit ? hit.v : undefined;
}

// Drop points that repeat the value before them.
function squash(points: Point[]): Point[] {
  const out: Point[] = [];
  for (const p of points) if (!out.length || out[out.length - 1].v !== p.v) out.push(p);
  return out;
}

const mainLabel = (p: Item) => (isProduct(p) ? "Cheapest way" : "Bundle price");

// The headline series: the effective price for a product, the listing price for a bundle.
export function mainSeries(p: Item, slot = 1, label = mainLabel(p)): Series {
  const h = (historyReady.value && p.hf) || p.h;
  return { key: p.s, label, slot, main: true, points: squash(h.map(([d, v]) => ({ d, v }))) };
}

// What it costs bought on its own, with gaps while it is out of stock on its own.
function aloneSeries(p: Product): Series | null {
  if (!historyReady.value || !p.o) return null;
  return { key: p.s + ":alone", label: "On its own", slot: 2, points: squash(p.o.map(([d, v, st]) => ({ d, v: st ? v : null }))) };
}

// Every part bought on its own, summed the way the build works out "parts alone": only on
// days every part was in stock on its own (a gap otherwise). Only drawn when every part's
// history is known.
function partsSeries(b: Item, bySku: Map<string, Product>): Series | null {
  if (!historyReady.value || isProduct(b) || !b.k.length) return null;
  const parts = b.k.map((s, i) => ({ p: bySku.get(s), q: b.kq?.[i] ?? 1 }));
  if (parts.some((x) => !x.p?.o)) return null;
  const days = [...new Set(parts.flatMap((x) => x.p!.o!.map((pt) => pt[0])))].sort();
  const points: Point[] = [];
  for (const d of days) {
    let sum = 0;
    for (const { p, q } of parts) {
      const pt = p!.o!.filter((o) => o[0] <= d).pop();
      if (!pt) { sum = NaN; break; }
      if (!pt[2]) { sum = -1; break; } // a part out of stock alone: no parts price that day
      sum += q * pt[1];
    }
    if (sum < 0) points.push({ d, v: null });
    else if (!Number.isNaN(sum)) points.push({ d, v: Math.round(sum * 100) / 100 });
  }
  return points.length ? { key: b.s + ":parts", label: "Parts alone", slot: 2, points: squash(points) } : null;
}

// One item in detail: its headline price plus the way of buying it the store compares against.
export function detailSeries(p: Item, bySku: Map<string, Product>): Series[] {
  const other = isProduct(p) ? (p.via || p.nb ? aloneSeries(p) : null) : partsSeries(p, bySku);
  return other ? [mainSeries(p), other] : [mainSeries(p)];
}

// Several items against each other: one line each.
export function compareSeries(items: Item[]): Series[] {
  return items.map((p, i) => mainSeries(p, i + 1, shortName(p.n)));
}

export interface Delta { label: string; then: number; diff: number; pct: number; from: string }

// Today's price against what it was N days ago, only where the history reaches back that far.
export function deltas(s: Series): Delta[] {
  const now = valueAt(s.points, TODAY);
  if (now == null || !s.points.length) return [];
  const start = s.points[0].d;
  const out: Delta[] = [];
  for (const n of [7, 30, 90]) {
    const from = isoOf(dayNum(TODAY) - n);
    if (from < start) continue;
    const then = valueAt(s.points, from);
    if (then == null) continue;
    out.push({ label: `${n} days ago`, then, diff: now - then, pct: (now - then) / then, from });
  }
  const first = s.points.find((p) => p.v != null);
  if (first && first.v != null) out.push({ label: "First seen", then: first.v, diff: now - first.v, pct: (now - first.v) / first.v, from: first.d });
  return out;
}

// Every date any series changed, newest first, with each series' value that day.
export function changeRows(series: Series[]) {
  const days = [...new Set(series.flatMap((s) => s.points.map((p) => p.d)))].sort().reverse();
  return days.map((d) => ({
    d,
    cells: series.map((s) => {
      const v = valueAt(s.points, d);
      const i = s.points.findIndex((p) => p.d === d);
      const prev = i > 0 ? s.points[i - 1].v : undefined;
      return { v, changed: i >= 0, diff: i > 0 && v != null && prev != null ? v - prev : null };
    }),
  }));
}
