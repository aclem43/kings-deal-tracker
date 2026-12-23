import { describe, expect, it } from "vitest";
import { saveFailed, savedStore } from "./savedStore";
import { parseList } from "@/composables/useShoppingList";
import { parseWatch } from "@/composables/useWatchList";

function fakeStorage(init: Record<string, string> = {}) {
  const data = new Map(Object.entries(init));
  const s = {
    full: false,
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => { if (s.full) throw new Error("QuotaExceededError"); data.set(k, v); },
    removeItem: (k: string) => { data.delete(k); },
  };
  return s;
}
const open = (s: ReturnType<typeof fakeStorage>, key = "k") =>
  savedStore<string[]>(key, { empty: () => [], parse: parseWatch, storage: () => s as unknown as Storage });

describe("savedStore", () => {
  it("writes straight away and reads it back", () => {
    const s = fakeStorage();
    open(s).update((v) => [...v, "A"]);
    expect(s.getItem("k")).toBe('["A"]');
    expect(open(s).value.value).toEqual(["A"]);
  });

  it("adds to what another tab saved instead of overwriting it", () => {
    const s = fakeStorage();
    const one = open(s), two = open(s);
    one.update((v) => [...v, "A"]);
    two.update((v) => [...v, "B"]); // never heard about A
    one.update((v) => [...v, "C"]);
    expect(open(s).value.value).toEqual(["A", "B", "C"]);
  });

  it("reports a failed save, keeps the change, and saves it once it can", () => {
    const s = fakeStorage({ k: '["A"]' });
    const st = open(s);
    s.full = true;
    st.update((v) => [...v, "B"]);
    expect(saveFailed.value).toBe(true);
    st.sync();
    expect(st.value.value).toEqual(["A", "B"]);
    s.full = false;
    st.update((v) => [...v, "C"]);
    expect(saveFailed.value).toBe(false);
    expect(s.getItem("k")).toBe('["A","B","C"]');
  });

  it("starts empty when what is stored can't be read", () => {
    expect(open(fakeStorage({ k: "{oops" })).value.value).toEqual([]);
  });
});

describe("stored formats", () => {
  it("keeps the good entries of a list and drops the rest", () => {
    expect(parseList('{"A":2,"B":0,"C":"x","D":99,"E":1.5}')).toEqual({ A: 2, D: 20, E: 1 });
    expect(parseList("[1]")).toEqual({});
    expect(parseList("null")).toEqual({});
  });
  it("keeps each starred SKU once", () => {
    expect(parseWatch('["A","A",3,"B"]')).toEqual(["A", "B"]);
    expect(parseWatch('{"A":1}')).toEqual([]);
  });
});
