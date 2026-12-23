import { savedStore } from "@/lib/savedStore";

// A price the shopping list should come in under. A static site can't send alerts, so
// this is checked whenever the site is opened in this browser, on any view.
const store = savedStore<number | null>("kings-list-target", {
  empty: () => null,
  parse: (raw) => { const n = parseFloat(raw); return Number.isFinite(n) && n > 0 ? n : null; },
  write: (v) => (v == null ? null : String(v)),
});

export function useListTarget() {
  const target = store.value;
  const set = (v: number | null) =>
    store.update(() => (v != null && Number.isFinite(v) && v > 0 ? Math.round(v * 100) / 100 : null));
  return { target, set };
}

// Met when every item can be bought today and the cheapest plan is at or under the target.
export function targetMet(total: number, complete: boolean, target: number | null): boolean {
  return target != null && complete && total <= target + 0.005;
}
