import { describe, expect, it } from "vitest";
import { historyReady } from "./data";
import { detailSeries, mainSeries } from "./history";
import { bundle, product } from "./testing";

describe("history series", () => {
  it("uses the recent history until the whole history has loaded", () => {
    const p = product("A", 10, 1, { h: [["2026-03-01", 10]], hf: [["2026-01-01", 12], ["2026-03-01", 10]] });
    historyReady.value = false;
    expect(mainSeries(p).points.map((x) => x.d)).toEqual(["2026-03-01"]);
    historyReady.value = true;
    expect(mainSeries(p).points.map((x) => x.d)).toEqual(["2026-01-01", "2026-03-01"]);
  });

  it("leaves a gap in 'parts alone' on days a part was out of stock on its own", () => {
    historyReady.value = true;
    const a = product("A", 50, 1, { o: [["2026-01-01", 50, 1], ["2026-01-05", 50, 0], ["2026-01-09", 50, 1]] });
    const c = product("C", 30, 1, { o: [["2026-01-01", 30, 1]] });
    const b = bundle("B", 70, [["A", 1], ["C", 2]], 1, { h: [["2026-01-01", 70]] });
    const parts = detailSeries(b, new Map([["A", a], ["C", c]]))[1];
    expect(parts.label).toBe("Parts alone");
    expect(parts.points).toEqual([
      { d: "2026-01-01", v: 110 },
      { d: "2026-01-05", v: null },
      { d: "2026-01-09", v: 110 },
    ]);
  });
});
