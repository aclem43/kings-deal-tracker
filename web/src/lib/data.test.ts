import { describe, expect, it } from "vitest";
import { bundleBadges, historyBadges, oftenText, productBadges, today } from "./data";
import { targetMet } from "@/composables/useListTarget";
import { bundle, product } from "./testing";

const texts = (bs: { text: string }[]) => bs.map((b) => b.text);

describe("badges", () => {
  it("never calls an out-of-stock price the all-time low", () => {
    const inStock = product("A", 80, 1, { lo: 80, hi: 100 });
    const out = product("B", 80, 0, { lo: 80, hi: 100, st: 0 });
    expect(texts(historyBadges(inStock))).toContain("All-time low");
    expect(texts(historyBadges(out))).not.toContain("All-time low");
  });

  it("only claims a saving over the alone price when it can be bought alone", () => {
    const sold = product("A", 80, 1, { via: "B1", sp: 100, sst: 1, sv: 0.2 });
    const notSold = product("A", 80, 1, { via: "B1", sp: 100, sst: 0, sv: 0 });
    expect(texts(productBadges(sold))).toContain("20% less than alone");
    expect(texts(productBadges(notSold)).join()).not.toMatch(/alone|Extras free/);
  });

  it("says when a bundle has no parts price to compare with", () => {
    const b = bundle("B", 100, [["A", 1], ["C", 1]], 1, { ps: 0, pm: 1 });
    expect(texts(bundleBadges(b))).toContain("1 part not sold alone");
    const all = bundle("B", 100, [["A", 1]], 1, { ps: 0, pm: 1 });
    expect(texts(bundleBadges(all))).toContain("Parts not sold alone");
    const priced = bundle("B", 80, [["A", 1]], 1, { ps: 100, sv: 0.2 });
    expect(texts(bundleBadges(priced))).toContain("20% off the parts");
  });

  it("says when a bundle's contents are unknown", () => {
    expect(texts(bundleBadges(bundle("B", 100, [], 1)))).toContain("Contents unknown");
    expect(texts(bundleBadges(bundle("B", 100, [["A", 1]], 1)))).not.toContain("Contents unknown");
  });
});

describe("how often today's price comes up", () => {
  it("calls a price rare when it came up on at most a fifth of in-stock days", () => {
    const rare = product("A", 80, 1, { lo: 70, hi: 100, pb: [3, 30] });
    expect(texts(historyBadges(rare))).toContain("Rare price");
    expect(oftenText(rare)).toBe("$80.00 or less on 3 of the last 30 days it was in stock");
    expect(texts(historyBadges(product("A", 80, 1, { lo: 70, hi: 100, pb: [10, 30] })))).not.toContain("Rare price");
    // Not when it's already the all-time low, out of stock, or there's too little to go on.
    expect(texts(historyBadges(product("A", 70, 1, { lo: 70, hi: 100, pb: [1, 30] })))).not.toContain("Rare price");
    expect(texts(historyBadges(product("A", 80, 0, { lo: 70, hi: 100, pb: [1, 30], st: 0 })))).not.toContain("Rare price");
    expect(texts(historyBadges(product("A", 80, 1, { lo: 70, hi: 100, pb: [1, 5] })))).not.toContain("Rare price");
  });
});

describe("list target", () => {
  it("is met only when everything can be bought at or under it", () => {
    expect(targetMet(99.99, true, 100)).toBe(true);
    expect(targetMet(100, true, 100)).toBe(true);
    expect(targetMet(100.5, true, 100)).toBe(false);
    expect(targetMet(50, false, 100)).toBe(false);
    expect(targetMet(50, true, null)).toBe(false);
  });
});

describe("today", () => {
  it("is a UTC-midnight date", () => {
    expect(today.toISOString().slice(10)).toBe("T00:00:00.000Z");
  });
});
