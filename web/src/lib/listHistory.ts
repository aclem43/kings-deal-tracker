import type { Bundle, Product } from "./data";
import { historyReady } from "./data";
import { optimise, type Buy, type Plan } from "./optimise";

// What a shopping list would have cost on each past day: the plan re-run on the prices
// and stock every listing had that day. Today's point is the same plan the page shows,
// so the history ends exactly on the headline total.
//
// Needs each listing's own change points (`o`), which come from history.json; until that
// has loaded this returns [] and, because it reads `historyReady`, re-runs once it has.

export interface ListPoint {
  d: string;         // ISO date the total started
  total: number;
  complete: boolean; // every item could be bought that day
  buys: Buy[];       // how that total was made up (on its own, or which bundles)
  separate: number | null; // every item bought on its own that day, if all were in stock alone
}

// Two plans are the same purchase when they buy the same listings the same number of times.
const planKey = (buys: Buy[]) => buys.map((b) => `${b.listing.s}x${b.count}`).sort().join(",");

type Pt = [string, number, number];

// Walks one listing's change points forward through the days, in order.
class Cursor {
  i = -1;
  constructor(readonly o: Pt[]) {}
  // Price and stock in effect on `day` (days must not go backwards); null before the listing existed.
  at(day: string): Pt | null {
    while (this.i + 1 < this.o.length && this.o[this.i + 1][0] <= day) this.i++;
    return this.i >= 0 ? this.o[this.i] : null;
  }
}

export function listHistory(needs: Map<string, number>, bySku: Map<string, Product>, bundles: Bundle[]): ListPoint[] {
  if (!historyReady.value) return [];
  const items = [...needs.keys()].map((s) => bySku.get(s)).filter((p): p is Product => !!p);
  if (!items.length || items.some((p) => !p.o)) return [];
  const related = bundles.filter((b) => b.o && b.k.some((s) => needs.has(s)));

  // One lightweight copy per listing, updated in place day by day. optimise() copies the
  // prices it uses into its plan, so reusing these objects across days is safe.
  const prods = new Map<string, Product>();
  const own = items.map((p) => {
    const copy = { ...p };
    prods.set(p.s, copy);
    return { copy, cur: new Cursor(p.o!) };
  });
  const bs = related.map((b) => ({ copy: { ...b }, cur: new Cursor(b.o!) }));
  const copies = bs.map((x) => x.copy);

  // The plan can only change on a day one of these listings changed.
  const days = [...new Set([...items, ...related].flatMap((l) => l.o!.map((pt) => pt[0])))].sort();

  // Prices often flip back to a state seen before, so plans are cached by that day's state.
  const plans = new Map<string, Plan>();
  const out: ListPoint[] = [];
  for (const day of days) {
    let key = "";
    for (const { copy, cur } of own) {
      const pt = cur.at(day);
      copy.sp = pt?.[1] ?? 0;
      copy.sst = pt?.[2] ?? 0;
      key += `${copy.sp}:${copy.sst},`;
    }
    for (const { copy, cur } of bs) {
      const pt = cur.at(day);
      copy.p = pt?.[1] ?? 0;
      copy.st = pt?.[2] ?? 0;
      key += copy.st ? `${copy.p},` : "-,"; // an out-of-stock bundle's price doesn't matter
    }
    let plan = plans.get(key);
    if (!plan) plans.set(key, (plan = optimise(needs, prods, copies)));
    const point = { d: day, total: plan.total, complete: !plan.unavailable.length, buys: plan.buys, separate: plan.separate };
    const last = out[out.length - 1];
    // A new row when the total moves, or when the same total now comes a different way.
    if (!last || last.total !== point.total || last.complete !== point.complete
      || planKey(last.buys) !== planKey(point.buys) || last.separate !== point.separate) out.push(point);
  }
  return out;
}
