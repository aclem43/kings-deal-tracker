import { beforeAll, describe, expect, it } from "vitest";
import { historyReady, type Bundle, type Product } from "./data";
import { listHistory } from "./listHistory";
import { optimise } from "./optimise";
import { bundle, day, product, rng, type Pt } from "./testing";

beforeAll(() => { historyReady.value = true; });

// The plain way: for every day any listing changed, look up each listing's state from
// scratch and re-run the plan. listHistory must give exactly the same totals and plans.
function reference(needs: Map<string, number>, items: Product[], bundles: Bundle[]) {
  const at = (o: Pt[], d: string) => o.filter((p) => p[0] <= d).pop() ?? null;
  const related = bundles.filter((b) => b.k.some((s) => needs.has(s)));
  const days = [...new Set([...items, ...related].flatMap((l) => l.o!.map((p) => p[0])))].sort();
  const out: { d: string; total: number; complete: boolean; buys: string }[] = [];
  for (const d of days) {
    const prods = new Map(items.map((p) => { const pt = at(p.o!, d); return [p.s, { ...p, sp: pt?.[1] ?? 0, sst: pt?.[2] ?? 0 }]; }));
    const bs = related.map((b) => { const pt = at(b.o!, d); return { ...b, p: pt?.[1] ?? 0, st: pt?.[2] ?? 0 }; });
    const plan = optimise(needs, prods, bs);
    out.push({ d, total: plan.total, complete: !plan.unavailable.length, buys: plan.buys.map((b) => `${b.listing.s}x${b.count}`).sort().join(",") });
  }
  return out;
}

// Random change points; prices often flip back to an earlier value, like the real data.
function series(r: ReturnType<typeof rng>, start: number, days: number): Pt[] {
  const prices = [r.int(20, 200), r.int(20, 200)];
  const o: Pt[] = [[day(start), prices[0], 1]];
  for (let d = start + 1; d < days; d++) {
    if (r.next() < 0.25) o.push([day(d), r.pick(prices), r.next() < 0.85 ? 1 : 0]);
  }
  return o;
}

describe("listHistory", () => {
  it("returns nothing until the whole history has loaded", () => {
    historyReady.value = false;
    const a = product("A", 10, 1, { o: [[day(0), 10, 1]] });
    expect(listHistory(new Map([["A", 1]]), new Map([["A", a]]), [])).toEqual([]);
    historyReady.value = true;
  });

  it("matches re-running the plan from scratch every day", () => {
    for (let seed = 1; seed <= 60; seed++) {
      const r = rng(seed);
      const skus = ["A", "B", "C"].slice(0, r.int(1, 3));
      const items = skus.map((s) => product(s, 0, 1, { o: series(r, r.int(0, 5), 40) }));
      const bundles = Array.from({ length: r.int(1, 5) }, (_, i) => {
        const parts = skus.filter(() => r.next() < 0.7).map((s) => [s, 1] as [string, number]);
        if (!parts.length) parts.push([r.pick(skus), 1]);
        return bundle(`B${i}`, 0, parts, 1, { o: series(r, r.int(0, 20), 40) });
      });
      const needs = new Map(skus.map((s) => [s, r.int(1, 2)]));
      const bySku = new Map(items.map((p) => [p.s, p]));

      const got = listHistory(needs, bySku, bundles);
      // listHistory keeps a day only when something about the plan changed; do the same.
      const want = reference(needs, items, bundles).filter((x, i, all) => {
        const prev = all[i - 1];
        return !prev || prev.total !== x.total || prev.complete !== x.complete || prev.buys !== x.buys;
      });
      const simplify = (pts: typeof got) => pts.map((x) => ({ d: x.d, total: x.total, complete: x.complete, buys: x.buys.map((b) => `${b.listing.s}x${b.count}`).sort().join(",") }));
      // listHistory also starts a row when the "each on its own" total moves; drop those to compare.
      const gotRows = simplify(got).filter((x, i, all) => {
        const prev = all[i - 1];
        return !prev || prev.total !== x.total || prev.complete !== x.complete || prev.buys !== x.buys;
      });
      expect(gotRows, `seed ${seed}`).toEqual(want);
    }
  });
});
