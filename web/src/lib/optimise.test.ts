import { describe, expect, it } from "vitest";
import { optimise } from "./optimise";
import { bundle, product, rng } from "./testing";
import type { Bundle, Product } from "./data";

// The cheapest cover, found by trying every count of every listing (tiny cases only).
function bruteForce(needs: Map<string, number>, products: Map<string, Product>, bundles: Bundle[]): number | null {
  const listings: { p: number; parts: [string, number][] }[] = [];
  for (const sku of needs.keys()) {
    const p = products.get(sku)!;
    if (p.sst) listings.push({ p: p.sp, parts: [[sku, 1]] });
  }
  for (const b of bundles) if (b.st) listings.push({ p: b.p, parts: b.k.map((k, i) => [k, b.kq![i]]) });
  const maxQty = Math.max(...needs.values());
  let best = Infinity;
  const rem = new Map(needs);
  const go = (i: number, cost: number) => {
    if (cost >= best) return;
    if ([...rem.values()].every((v) => v <= 0)) { best = cost; return; }
    if (i === listings.length) return;
    const l = listings[i];
    for (let n = 0; n <= maxQty; n++) {
      for (const [s, q] of l.parts) if (rem.has(s)) rem.set(s, rem.get(s)! - q * n);
      go(i + 1, cost + l.p * n);
      for (const [s, q] of l.parts) if (rem.has(s)) rem.set(s, rem.get(s)! + q * n);
    }
  };
  go(0, 0);
  return best === Infinity ? null : Math.round(best * 100) / 100;
}

describe("optimise", () => {
  it("prefers a bundle that is cheaper than its parts, counting extras as free", () => {
    const a = product("A", 100), b = product("B", 50), c = product("C", 30);
    const products = new Map([a, b, c].map((p) => [p.s, p]));
    const plan = optimise(new Map([["A", 1], ["B", 1]]), products, [bundle("AB+C", 120, [["A", 1], ["B", 1], ["C", 1]])]);
    expect(plan.total).toBe(120);
    expect(plan.separate).toBe(150);
    expect(plan.buys).toHaveLength(1);
    expect(plan.buys[0].extras).toEqual([["C", 1]]);
    expect(plan.exact).toBe(true);
  });

  it("buys the same bundle twice when that is cheapest", () => {
    const a = product("A", 100);
    const plan = optimise(new Map([["A", 4]]), new Map([["A", a]]), [bundle("A2", 150, [["A", 2]])]);
    expect(plan.total).toBe(300);
    expect(plan.buys[0].count).toBe(2);
  });

  it("reports items nobody sells in stock and drops the separate total", () => {
    const a = product("A", 100), b = product("B", 50, 0);
    const plan = optimise(new Map([["A", 1], ["B", 1]]), new Map([[a.s, a], [b.s, b]]), []);
    expect(plan.unavailable).toEqual(["B"]);
    expect(plan.total).toBe(100);
    expect(plan.separate).toBeNull();
  });

  it("ignores out-of-stock bundles", () => {
    const a = product("A", 100);
    const plan = optimise(new Map([["A", 1]]), new Map([["A", a]]), [bundle("cheap", 10, [["A", 1]], 0)]);
    expect(plan.total).toBe(100);
  });

  it("matches a brute-force search on random small lists", () => {
    for (let seed = 1; seed <= 300; seed++) {
      const r = rng(seed);
      const skus = ["A", "B", "C", "D"].slice(0, r.int(1, 4));
      const products = new Map(skus.map((s) => [s, product(s, r.int(10, 200), r.next() < 0.85 ? 1 : 0)]));
      const bundles = Array.from({ length: r.int(0, 6) }, (_, i) => {
        const parts = skus.filter(() => r.next() < 0.6).map((s) => [s, r.int(1, 2)] as [string, number]);
        if (!parts.length) parts.push([r.pick(skus), 1]);
        if (r.next() < 0.5) parts.push([`X${i}`, 1]); // an extra not on the list
        return bundle(`B${i}`, r.int(20, 400), parts, r.next() < 0.85 ? 1 : 0);
      });
      const needs = new Map(skus.map((s) => [s, r.int(1, 3)]));
      const plan = optimise(needs, products, bundles);
      const expected = bruteForce(needs, products, bundles);
      if (expected == null) {
        expect(plan.unavailable.length, `seed ${seed}`).toBeGreaterThan(0);
      } else {
        expect(plan.total, `seed ${seed}`).toBeCloseTo(expected, 2);
        expect(plan.unavailable, `seed ${seed}`).toEqual([]);
      }
      // Whatever the plan buys must cover the list (apart from what can't be bought).
      const got = new Map<string, number>();
      for (const b of plan.buys) for (const [s, q] of b.covers) got.set(s, (got.get(s) ?? 0) + q);
      for (const [s, q] of needs) if (!plan.unavailable.includes(s)) expect(got.get(s), `seed ${seed} ${s}`).toBe(q);
    }
  });
});
